# Project Progress: Clinic Hours Assistant

## Development History

### 2026-05-13: Terminal Input Helper Implementation
- **Problem:** User experienced cursor jumping and IME issues (Bopomofo) when typing Traditional Chinese directly into Windows Terminal.
- **Solution:** Developed a lightweight Python GUI application (`terminal_helper_app`) to act as a horizontal input bar.
- **Features:**
    - Horizontal "bar" layout (800x120) that stays on top.
    - Large font support (Microsoft JhengHei 14-16) for clear visibility.
    - Automatic focus switching to Windows Terminal/PowerShell/CMD.
    - Persistent "Saved Commands" via a JSON-backed Combobox.
    - Fallback `Alt+Tab` logic to ensure text is sent to the previously active window if specific titles are not found.
- **Location:** `D:\GeminiCLI\Clinic_hours\terminal_helper_app\main.py`
- **Status:** Completed and Verified.

### Schedule Generator UI Corrections
- **Objective:** Refine the HTML/Canvas-based schedule generator to match visual requirements.
- **Features & Fixes:**
    - Implemented auto-rendering upon template load/data change.
    - Added dark green PRP promotional text at the bottom.
    - Styled title with custom font (`王漢宗顏楷體繁`), specific color (`#006030`), right-alignment, and drop shadow.
    - Perfectly centered shift text (Doctor names) within grid cells.
    - Adjusted left sidebar layout: separated "早/晚" (left-aligned) from vertically stacked shift times (right-aligned) to prevent overlap.
- **Location:** `D:\GeminiCLI\Clinic_hours\schedule_generator\index.html`
- **Status:** Completed.