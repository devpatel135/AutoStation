"""Passive, bounded data assets and dependency declarations. No decoding UI or installers."""
import hashlib
import json
import re
import struct
import zlib
from fastapi import HTTPException

MANIFEST = 'autostation.assets.json'
DEPENDENCIES = 'autostation.dependencies.json'


def require(ok, message):
    if not ok:
        raise HTTPException(422, message)


def binary_path(path):
    return path.startswith('assets/') and path.endswith('.png')


def check_png(data):
    """Accept static PNG only; bounded pixels/inflation, CRCs, no metadata/embedded payload."""
    require(isinstance(data, bytes) and 45 <= len(data) <= 250000 and data[:8] == b'\x89PNG\r\n\x1a\n', 'Invalid PNG data asset')
    offset, kinds, compressed, dimensions = 8, [], bytearray(), None
    while offset < len(data):
        require(offset + 12 <= len(data), 'Truncated PNG asset')
        size = struct.unpack('>I', data[offset:offset+4])[0]
        kind = data[offset+4:offset+8]
        end = offset + 12 + size
        require(end <= len(data) and kind in {b'IHDR', b'PLTE', b'tRNS', b'IDAT', b'IEND'}, 'PNG metadata, animation or unknown chunks are not supported')
        body = data[offset+8:end-4]
        require(zlib.crc32(kind + body) & 0xffffffff == struct.unpack('>I', data[end-4:end])[0], 'PNG checksum mismatch')
        if kind == b'IHDR':
            require(not kinds and size == 13, 'Invalid PNG header')
            w, h, depth, color, compression, filtering, interlace = struct.unpack('>IIBBBBB', body)
            require(1 <= w <= 2048 and 1 <= h <= 2048 and w*h <= 1000000 and depth == 8 and color in {0,2,4,6} and compression == filtering == interlace == 0, 'Only bounded non-interlaced 8-bit PNG assets are supported')
            dimensions = (w, h, {0:1,2:3,4:2,6:4}[color])
        if kind == b'IDAT':
            require(dimensions is not None and b'IEND' not in kinds, 'Invalid PNG chunk order')
            compressed.extend(body)
        if kind == b'IEND':
            require(size == 0 and end == len(data), 'PNG trailing content is not supported')
        kinds.append(kind); offset = end
    require(kinds and kinds[-1] == b'IEND' and compressed and dimensions, 'Incomplete PNG asset')
    expected = dimensions[1] * (1 + dimensions[0]*dimensions[2])
    try:
        inflater = zlib.decompressobj()
        decoded = inflater.decompress(bytes(compressed), expected + 1)
        require(len(decoded) == expected and inflater.eof and not inflater.unused_data and not inflater.unconsumed_tail, 'Invalid or oversized PNG pixel stream')
        stride = 1 + dimensions[0]*dimensions[2]
        require(all(decoded[i] <= 4 for i in range(0, expected, stride)), 'Invalid PNG row filter')
    except zlib.error:
        raise HTTPException(422, 'Invalid PNG pixel stream') from None


def asset_manifest(files):
    assets = {}
    for path, data in sorted(files.items()):
        if isinstance(data, bytes):
            require(binary_path(path), 'Binary data is limited to assets/*.png')
            check_png(data)
            assets[path] = {'sha256': hashlib.sha256(data).hexdigest(), 'size': len(data), 'media_type': 'image/png'}
    return {'schema_version': 1, 'assets': assets}


def validate(files):
    expected = asset_manifest(files)
    if expected['assets'] or MANIFEST in files:
        try:
            manifest = json.loads(files.get(MANIFEST, 'null'))
        except (ValueError, TypeError):
            manifest = None
        require(manifest == expected, 'Data asset manifest is missing or does not match source bytes')
    if DEPENDENCIES in files:
        try:
            config = json.loads(files[DEPENDENCIES])
        except (ValueError, TypeError):
            config = None
        require(isinstance(config, dict) and set(config) == {'schema_version', 'python', 'node'} and type(config['schema_version']) is int and config['schema_version'] == 1, 'Invalid dependency declaration')
        for ecosystem in ('python', 'node'):
            values = config[ecosystem]
            require(isinstance(values, dict) and len(values) <= 30, 'Declare at most 30 dependencies per runtime')
            for package, version in values.items():
                require(isinstance(package, str) and len(package) <= 100 and re.fullmatch(r'(?:@[a-z0-9-]+/)?[a-z0-9][a-z0-9._-]*', package) and isinstance(version, str) and re.fullmatch(r'\d{1,5}\.\d{1,5}\.\d{1,5}(?:[-+][a-zA-Z0-9.-]{1,40})?', version), 'Dependencies require simple names and exact pinned versions; URLs, hooks and version ranges are not accepted')


def add_manifest(files):
    expected = asset_manifest(files)
    if expected['assets'] and MANIFEST not in files:
        files[MANIFEST] = json.dumps(expected, sort_keys=True, indent=2) + '\n'
