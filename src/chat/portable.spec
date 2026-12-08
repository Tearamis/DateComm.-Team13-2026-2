analysis = Analysis(['portable_entry.py'], pathex=[SPECPATH], binaries=[], datas=[],
                    hiddenimports=[], hookspath=[], runtime_hooks=[], excludes=[], noarchive=False)
pyz = PYZ(analysis.pure)

def launcher(name, console):
    return EXE(pyz, analysis.scripts, [], exclude_binaries=True, name=name,
               console=console, debug=False, strip=False, upx=False)

coll = COLLECT(launcher('UDP_Chat', False), launcher('UDP_Server', True),
               launcher('UDP_Test', True), analysis.binaries, analysis.datas,
               strip=False, upx=False, name='UDP_Chat_Windows')
