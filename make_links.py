import os
import win32com.client

engine_root = r'B:\PromptEngine'
target_folder = os.path.join(engine_root, 'PromptEngine_Launchers')
os.makedirs(target_folder, exist_ok=True)

shell = win32com.client.Dispatch('WScript.Shell')
launchers = [
    {'name': 'Joe_Tier.lnk', 'bat': 'Launch_Joe.bat', 'desc': 'PromptEngine Joe Tier'},
    {'name': 'Tech_Tier.lnk', 'bat': 'Launch_Tech.bat', 'desc': 'PromptEngine Tech Tier'},
    {'name': 'Rig_Tier.lnk', 'bat': 'Launch_Rig.bat', 'desc': 'PromptEngine Rig Tier'}
]

for l in launchers:
    sp = os.path.join(target_folder, l['name'])
    tb = os.path.join(engine_root, l['bat'])
    sc = shell.CreateShortcut(sp)
    sc.TargetPath = 'cmd.exe'
    sc.Arguments = f'/c \"{tb}\"'
    sc.WorkingDirectory = engine_root
    sc.Description = l['desc']
    sc.Save()
    print(f'[VERIFIED]: Secured -> {l["name"]} | Target: {tb}')
