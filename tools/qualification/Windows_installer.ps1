<# Native disposable-machine exercise. Default: read-only preflight. No business login. #>
[CmdletBinding()]
param(
 [Parameter(Mandatory=$true)][string]$Installer,
 [Parameter(Mandatory=$true)][string]$Version,
 [Parameter(Mandatory=$true)][string]$Report,
 [string]$Automation='automation-health-check',
 [string]$CandidateId='',
 [switch]$AllowInstall,[switch]$AllowUnsigned,[switch]$DisposableEnvironment,
 [string]$EnvironmentId='',[string]$CleanSnapshotId='',
 [string]$UpgradeInstaller='',[string]$SecondInstaller='',
 [string]$SecondAutomation='automation-health-check-isolation',
 [switch]$TestNativeCredentials,[int]$TimeoutS=180
)
$ErrorActionPreference='Stop'
$root=Join-Path $env:LOCALAPPDATA 'AUTOMAGIX'
$checks=New-Object System.Collections.Generic.List[object]
$installed=New-Object System.Collections.Generic.List[string]
$data=[ordered]@{schema_version=1;candidate_id=$CandidateId;automation=$Automation;version=$Version;platform='windows';architecture=([System.Runtime.InteropServices.RuntimeInformation]::OSArchitecture.ToString().ToLower());artifact=@{path=[IO.Path]::GetFullPath($Installer);sha256=''};environment=@{os=[Environment]::OSVersion.VersionString;disposable_asserted=[bool]$DisposableEnvironment;environment_id=$EnvironmentId;clean_snapshot_id=$CleanSnapshotId;clean_host_verified=$false};checks=$checks;qualified=$false;started_at=[DateTime]::UtcNow.ToString('o')}
function Check([string]$name,[bool]$ok,[string]$detail){
 $checks.Add(@{name=$name;status=$(if($ok){'pass'}else{'fail'});details=$detail})
 if(-not $ok){throw "$name : $detail"}
}
function Blocked([string]$name,[string]$detail){$checks.Add(@{name=$name;status='blocked';details=$detail})}
function Native([string]$name,[string]$exe,[string[]]$arguments,[int[]]$accepted=@(0)){
 $preference=$ErrorActionPreference;$ErrorActionPreference='Continue'
 try{$output=(& $exe @arguments 2>&1|Out-String);$code=$LASTEXITCODE}finally{$ErrorActionPreference=$preference}
 $checks.Add(@{name=$name;status=$(if($accepted -contains $code){'pass'}else{'fail'});details=$output.Substring([Math]::Max(0,$output.Length-12000));command=@($exe)+$arguments;returncode=$code})
 if($accepted -notcontains $code){throw "$name failed: $code"}
}
function Wait-Installer([string]$name,[string]$file,[string[]]$arguments){
 $p=Start-Process -FilePath $file -ArgumentList $arguments -PassThru
 if(-not $p.WaitForExit($TimeoutS*1000)){Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue;throw "$name timed out"}
 $checks.Add(@{name=$name;status=$(if($p.ExitCode -eq 0){'pass'}else{'fail'});details='Actual installer exit code';command=@($file)+$arguments;returncode=$p.ExitCode})
 if($p.ExitCode -ne 0){throw "$name failed: $($p.ExitCode)"}
}
function Install-Candidate([string]$file,[string]$name,[string]$phase){
 $sig=Get-AuthenticodeSignature -LiteralPath $file
 $checks.Add(@{name="$phase-authenticode";status=$(if($sig.Status -eq 'Valid'){'pass'}elseif($AllowUnsigned){'blocked'}else{'fail'});native_verdict=$sig.Status.ToString();details='Actual Get-AuthenticodeSignature verdict';command=@('Get-AuthenticodeSignature',$file)})
 if($sig.Status -ne 'Valid' -and -not $AllowUnsigned){throw 'Signing rejected; internal exercise requires explicit AllowUnsigned'}
 $installed.Add($name)
 Wait-Installer "$phase-install" $file @('/S','/NORUN')
 Check "$phase-payload" (Test-Path -LiteralPath (Join-Path $root "automations\$name\main.py")) 'Portable payload installed'
 Native "$phase-schedule" 'schtasks.exe' @('/Query','/TN',"AUTOMAGIX\$name-daily",'/XML')
}
function Run-Portable([string]$name,[string]$phase){
 $python=Join-Path $root 'python\python.exe'
 Check "$phase-runtime" (Test-Path -LiteralPath $python) 'Use installer-bundled Python, no developer runtime'
 $env:AUTOMAGIX_HOME=$root;$env:PYTHONPATH=Join-Path $root 'wrapper-core'
 $env:AUTOMAGIX_LOG_TRANSPORT='dir';$env:AUTOMAGIX_LOG_REMOTE=Join-Path $root "qualification-logs-$phase"
 $env:AUTOMAGIX_NO_REMEDIATION='1';$env:AUTOMAGIX_NO_TOAST='1'
 $registry=Join-Path $root "qualification-registry-$phase";New-Item -ItemType Directory -Force $registry|Out-Null
 $v=(Get-Content -LiteralPath (Join-Path $root "automations\$name\VERSION") -Raw).Trim()
 $manifest="schema_version: 1`nautomations:`n  ${name}:`n    status: active`n    rings: {dev: '$v', pilot: '$v', broad: '$v'}`n    versions: {}`n    schedule:`n      timezone: UTC`n      slots:`n        - {id: daily, type: daily, time: '09:00', params: {}}`n"
 [IO.File]::WriteAllText((Join-Path $registry 'manifest.yaml'),$manifest);$env:AUTOMAGIX_REGISTRY_URL=$registry
 Native "$phase-run" $python @('-m','wrapper_core','run',$name,'--slot','daily')
 $good=@(Get-ChildItem -LiteralPath $env:AUTOMAGIX_LOG_REMOTE -Recurse -Filter *.json|ForEach-Object{try{Get-Content $_.FullName -Raw|ConvertFrom-Json}catch{}}|Where-Object{$_.kind -eq 'run' -and $_.automation -eq $name -and $_.status -eq 'success' -and $_.result.healthy -eq $true})
 Check "$phase-result" ($good.Count -gt 0) 'Actual installed lifecycle produced healthy=True'
 if($TestNativeCredentials -and $phase -eq 'initial'){
  $code="import secrets,uuid;from wrapper_core import secrets as v;t='qualification/'+uuid.uuid4().hex;x=secrets.token_urlsafe(32)`ntry:`n v.credman_write(t,x)`n assert v.credman_read(t)==x`nfinally:`n v.credman_delete(t)"
  Native 'native-vault-roundtrip' $python @('-c',$code)
 }
}
$saved=@{};foreach($key in @('AUTOMAGIX_HOME','PYTHONPATH','AUTOMAGIX_LOG_TRANSPORT','AUTOMAGIX_LOG_REMOTE','AUTOMAGIX_NO_REMEDIATION','AUTOMAGIX_NO_TOAST','AUTOMAGIX_REGISTRY_URL')){$saved[$key]=[Environment]::GetEnvironmentVariable($key,'Process')}
try{
 Check 'native-windows' ($env:OS -eq 'Windows_NT') 'Requires real Windows'
 $principal=New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
 Check 'standard-user' (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) 'Do not elevate the exercise'
 Check 'artifact' (Test-Path -LiteralPath $Installer -PathType Leaf) 'Candidate exists'
 $data.artifact.sha256=(Get-FileHash -LiteralPath $Installer -Algorithm SHA256).Hash.ToLower()
 Check 'portable-name' ($Automation -match '^automation-health-check(?:-[a-z0-9]+)?$') 'Only reviewed portable candidate family permitted'
 Check 'clean-product-state' (-not (Test-Path -LiteralPath $root)) 'No pre-existing user installation may be touched'
 $tasks=@(Get-ScheduledTask -ErrorAction SilentlyContinue|Where-Object{$_.TaskPath -like '\AUTOMAGIX\*'})
 Check 'clean-jobs' ($tasks.Count -eq 0) 'No pre-existing AutoStation jobs'
 $data.environment.clean_preflight='Product paths/jobs absent; OS cleanliness remains operator-attested'
 if(-not $AllowInstall){Blocked 'native-installation' 'Preflight only; no mutation authorized'}else{
  Check 'disposable-consent' ([bool]$DisposableEnvironment -and $EnvironmentId -ne '' -and $CleanSnapshotId -ne '') 'Mutation requires disposable assertion and snapshot identity'
  Install-Candidate $Installer $Automation 'initial';Run-Portable $Automation 'initial'
  if($UpgradeInstaller){Check 'distinct-upgrade' ((Get-FileHash $UpgradeInstaller -Algorithm SHA256).Hash.ToLower() -ne $data.artifact.sha256) 'Upgrade is a distinct candidate';Install-Candidate $UpgradeInstaller $Automation 'upgrade';Run-Portable $Automation 'upgrade'}else{Blocked 'upgrade' 'No upgrade pair supplied'}
  if($SecondInstaller){Check 'second-name' ($SecondAutomation -match '^automation-health-check(?:-[a-z0-9]+)?$' -and $SecondAutomation -ne $Automation) 'Second is a distinct portable candidate';Install-Candidate $SecondInstaller $SecondAutomation 'second';Run-Portable $SecondAutomation 'second'}else{Blocked 'two-app-isolation' 'No second portable candidate supplied'}
 }
}catch{$checks.Add(@{name='exercise-error';status='fail';details=$_.Exception.Message})}
finally{
 foreach($name in @($installed|Select-Object -Unique|Sort-Object -Descending)){
  try{
   $uninstall=Join-Path $root "uninstall-$name.exe"
   if(Test-Path -LiteralPath $uninstall){Wait-Installer "uninstall-$name" $uninstall @('/S')}
   Native "uninstall-schedule-$name" 'schtasks.exe' @('/Query','/TN',"AUTOMAGIX\$name-daily") @(1)
   Check "uninstall-payload-$name" (-not (Test-Path -LiteralPath (Join-Path $root "automations\$name"))) 'Candidate payload removed'
   foreach($other in @($installed|Where-Object{$_ -ne $name -and (Test-Path -LiteralPath (Join-Path $root "automations\$_"))})){Check "isolation-$other" (Test-Path -LiteralPath (Join-Path $root 'wrapper-core\wrapper_core\__init__.py')) 'Other installed automation retains shared runtime'}
  }catch{$checks.Add(@{name="cleanup-$name";status='fail';details=$_.Exception.Message})}
 }
 foreach($key in $saved.Keys){[Environment]::SetEnvironmentVariable($key,$saved[$key],'Process')}
 $data.completed_at=[DateTime]::UtcNow.ToString('o')
 $dir=Split-Path -Parent ([IO.Path]::GetFullPath($Report));New-Item -ItemType Directory -Force $dir|Out-Null
 [IO.File]::WriteAllText([IO.Path]::GetFullPath($Report),($data|ConvertTo-Json -Depth 12))
}
if(@($checks|Where-Object{$_.status -eq 'fail'}).Count -gt 0){exit 1};exit 0
