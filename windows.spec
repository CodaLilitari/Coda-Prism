# -*- mode: python ; coding: utf-8 -*-
# Supply external --distpath and --workpath. Keep generated runtime trees out of the source folder.
from pathlib import Path
from PyInstaller.utils.hooks import copy_metadata
from PIL import Image
from PySide6.QtWidgets import QApplication
from prism.widgets import mark
icon=Path(workpath)/"prism.ico"
app=QApplication.instance() or QApplication([])
art=mark(256).toImage()
art.save(str(icon.with_suffix(".png")))
Image.open(icon.with_suffix(".png")).save(icon, sizes=[(i,i) for i in (16,24,32,48,64,128,256)])
a=Analysis(['launcher.py'],pathex=[SPECPATH],binaries=[],
           datas=[('bridges/sith_exchange.py','bridges')]+copy_metadata("mcp")+copy_metadata("mcp-types"),
           hiddenimports=["bridges","PIL.ImageQt","mcp.server.mcpserver","mcp.server.stdio"],
           excludes=["pytest","tkinter","PySide6.QtQml","PySide6.QtNetwork","PySide6.QtOpenGL","IPython"],
           noarchive=False)
pyz=PYZ(a.pure)
def program(name,console):
    return EXE(pyz,a.scripts,[],exclude_binaries=True,name=name,debug=False,strip=False,upx=False,
               console=console,icon=str(icon))
gui=program("Coda Prism",False)
cli=program("prism",True)
coll=COLLECT(gui,cli,a.binaries,a.datas,strip=False,upx=False,name="CodaPrism")

