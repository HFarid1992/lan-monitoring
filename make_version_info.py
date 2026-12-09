"""Writes version_info.txt (Windows exe metadata) from APP_VERSION in app.py."""
import re
import sys

src = open("app.py", encoding="utf-8").read()
version = re.search(r'^APP_VERSION\s*=\s*"([^"]+)"', src, re.M).group(1)
nums = [int(x) for x in re.findall(r"\d+", version)][:4]
nums += [0] * (4 - len(nums))
tup = ", ".join(str(n) for n in nums)
text = f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers=({tup}), prodvers=({tup}), mask=0x3f, flags=0x0, OS=0x40004, fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('040904B0', [
      StringStruct('CompanyName', 'Lan Monitoring'),
      StringStruct('FileDescription', 'Lan Monitoring'),
      StringStruct('FileVersion', '{version}'),
      StringStruct('InternalName', 'LanMonitoring'),
      StringStruct('OriginalFilename', 'LanMonitoring.exe'),
      StringStruct('ProductName', 'Lan Monitoring'),
      StringStruct('ProductVersion', '{version}')])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
"""
open("version_info.txt", "w", encoding="utf-8").write(text)
print(version)
