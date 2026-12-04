# PyInstaller configuration
# Build with: pyinstaller hotel.spec

block_cipher = None

a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=[],
    # assets/DerycodeHotel.ico is not in the repository; drop this line or add
    # the icon, otherwise the build stops with "Unable to find ...".
    datas=[('assets\\DerycodeHotel.ico', 'assets')],
    # The backends are imported lazily, inside make_repository(), so PyInstaller
    # cannot see them. Without these lines a bundled app that is pointed at
    # HOTEL_BACKEND=firebase or =api fails at runtime with ImportError.
    hiddenimports=[
        'repository',
        'sqlite_repository',
        'api_repository',
        'firebase_repository',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)
pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name='DerycodeHotel',
    icon='assets\\DerycodeHotel.ico',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
)
