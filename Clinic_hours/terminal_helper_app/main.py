import tkinter as tk
from tkinter import ttk, messagebox
import json
import os
import pyperclip
import pyautogui
import pygetwindow as gw
import time

# Configuration
CONFIG_FILE = 'commands.json'
# 擴展關鍵字以更容易找到終端機視窗
TERMINAL_KEYWORDS = ['terminal', 'powershell', 'cmd', '命令提示字元', 'ubuntu', 'gemini', 'bash', 'admin', 'ps']

class TerminalHelperApp:
    def __init__(self, root):
        self.root = root
        self.root.title("Terminal Input Helper")
        self.root.geometry("800x120") # 橫向長條狀
        self.root.attributes("-topmost", True) # 視窗最上層
        
        # 確保在執行檔目錄下尋找設定檔
        os.chdir(os.path.dirname(os.path.abspath(__file__)))
        self.commands = self.load_commands()
        
        # 設定樣式讓字體變大
        self.style = ttk.Style()
        self.style.configure('TButton', font=('Microsoft JhengHei', 12))
        self.style.configure('TLabel', font=('Microsoft JhengHei', 12))
        
        self.setup_ui()

    def setup_ui(self):
        main_frame = ttk.Frame(self.root, padding=10)
        main_frame.pack(fill="both", expand=True)
        
        # 第一列：輸入框與送出/儲存按鈕
        top_row = ttk.Frame(main_frame)
        top_row.pack(fill="x", pady=(0, 5))
        
        ttk.Label(top_row, text="輸入:", font=('Microsoft JhengHei', 14)).pack(side="left", padx=(0, 5))
        
        self.input_var = tk.StringVar()
        self.entry = ttk.Entry(top_row, textvariable=self.input_var, font=('Microsoft JhengHei', 16))
        self.entry.pack(side="left", fill="x", expand=True, padx=5)
        self.entry.bind("<Return>", lambda e: self.send_to_terminal())
        
        send_btn = ttk.Button(top_row, text="送出 (Enter)", command=self.send_to_terminal)
        send_btn.pack(side="left", padx=5)
        
        save_btn = ttk.Button(top_row, text="儲存常用", command=self.save_current_input)
        save_btn.pack(side="left", padx=5)
        
        # 第二列：常用指令下拉選單
        bottom_row = ttk.Frame(main_frame)
        bottom_row.pack(fill="x", pady=5)
        
        ttk.Label(bottom_row, text="常用:", font=('Microsoft JhengHei', 14)).pack(side="left", padx=(0, 5))
        
        self.combo = ttk.Combobox(bottom_row, values=self.commands, font=('Microsoft JhengHei', 14), state="readonly")
        self.combo.pack(side="left", fill="x", expand=True, padx=5)
        self.combo.bind("<<ComboboxSelected>>", self.on_combo_select)
        
        del_btn = ttk.Button(bottom_row, text="刪除選取", command=self.delete_selected)
        del_btn.pack(side="left", padx=5)

    def load_commands(self):
        if os.path.exists(CONFIG_FILE):
            try:
                with open(CONFIG_FILE, 'r', encoding='utf-8') as f:
                    return json.load(f)
            except Exception:
                pass
        return []

    def save_commands(self):
        try:
            with open(CONFIG_FILE, 'w', encoding='utf-8') as f:
                json.dump(self.commands, f, ensure_ascii=False, indent=2)
        except Exception as e:
            messagebox.showerror("錯誤", f"無法儲存指令: {e}")
            
    def update_combo(self):
        self.combo['values'] = self.commands
        if not self.commands:
            self.combo.set('')

    def find_terminal(self):
        # 尋找包含關鍵字的視窗
        windows = gw.getAllWindows()
        for w in windows:
            title_lower = w.title.lower()
            if not w.isMinimized and any(k in title_lower for k in TERMINAL_KEYWORDS) and "terminal input helper" not in title_lower:
                return w
        return None

    def send_to_terminal(self):
        text = self.input_var.get().strip()
        if not text:
            return
        self.perform_send(text)
        self.input_var.set("")

    def on_combo_select(self, event):
        text = self.combo.get()
        if text:
            self.perform_send(text)
            self.combo.set('')

    def perform_send(self, text):
        terminal = self.find_terminal()
        pyperclip.copy(text)
        
        try:
            if terminal:
                terminal.activate()
            else:
                # 備案：如果找不到特定標題，直接 Alt+Tab 切回上一個視窗
                pyautogui.hotkey('alt', 'tab')
        except Exception:
            pyautogui.hotkey('alt', 'tab')
            
        time.sleep(0.2) # 等待視窗切換焦點
        pyautogui.hotkey('ctrl', 'v')
        pyautogui.press('enter')

    def save_current_input(self):
        text = self.input_var.get().strip()
        if text and text not in self.commands:
            self.commands.append(text)
            self.update_combo()
            self.save_commands()

    def delete_selected(self):
        text = self.combo.get()
        if text in self.commands:
            self.commands.remove(text)
            self.update_combo()
            self.save_commands()

if __name__ == "__main__":
    root = tk.Tk()
    app = TerminalHelperApp(root)
    root.mainloop()
