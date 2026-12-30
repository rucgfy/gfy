import sys, json, tkinter as tk
from tkinter import filedialog

root = tk.Tk()
root.withdraw()
root.wm_attributes("-topmost", True)
result = (
    filedialog.askdirectory(title="选择项目目录", parent=root)
    if sys.argv[1] == "folder"
    else filedialog.askopenfilenames(title="选择允许发送的文件", parent=root)
)
print(json.dumps(result))
root.destroy()
