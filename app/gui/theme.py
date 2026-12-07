"""深色主题（紫→粉强调色，与图标一致）。"""

BG = "#14141b"
PANEL = "#1c1c26"
PANEL2 = "#232331"
BORDER = "#2e2e40"
TEXT = "#ebe8f5"
TEXT2 = "#a29db8"
TEXT3 = "#6f6a86"
ACCENT = "#8b5cff"
ACCENT2 = "#ff5ca8"
GOOD = "#3ecf8e"
WARN = "#f5b84b"
BAD = "#ff6b6b"

QSS = f"""
* {{ font-family: "Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI"; font-size: 10pt; color: {TEXT}; }}
QMainWindow, QDialog {{ background: {BG}; }}
QWidget#Panel {{ background: {PANEL}; border-radius: 10px; }}
QWidget#Header {{ background: {PANEL}; border-bottom: 1px solid {BORDER}; }}
QLabel#Title {{ font-size: 13pt; font-weight: 600; }}
QLabel#Section {{ color: {TEXT2}; font-weight: 600; font-size: 9.5pt; padding-top: 4px; }}
QLabel#Hint {{ color: {TEXT3}; font-size: 9pt; }}
QLabel#Info {{ color: {TEXT2}; }}
QToolTip {{ background: {PANEL2}; color: {TEXT}; border: 1px solid {BORDER}; padding: 6px; }}

QPlainTextEdit, QTextEdit, QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox {{
    background: {PANEL2}; border: 1px solid {BORDER}; border-radius: 7px; padding: 5px 8px;
    selection-background-color: {ACCENT};
}}
QPlainTextEdit:focus, QTextEdit:focus, QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {{
    border: 1px solid {ACCENT};
}}
QPlainTextEdit:disabled, QLineEdit:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled, QComboBox:disabled {{
    color: {TEXT3}; background: #1a1a23;
}}
QComboBox::drop-down {{ border: none; width: 22px; }}
QComboBox QAbstractItemView {{ background: {PANEL2}; border: 1px solid {BORDER}; selection-background-color: {ACCENT}; outline: 0; }}
QSpinBox::up-button, QSpinBox::down-button, QDoubleSpinBox::up-button, QDoubleSpinBox::down-button {{ width: 16px; border: none; }}

QPushButton {{
    background: {PANEL2}; border: 1px solid {BORDER}; border-radius: 7px; padding: 6px 12px;
}}
QPushButton:hover {{ border-color: {ACCENT}; background: #2a2a3b; }}
QPushButton:pressed {{ background: #30304a; }}
QPushButton:disabled {{ color: {TEXT3}; border-color: #25252f; }}
QPushButton:checked {{ background: #3a2f66; border-color: {ACCENT}; }}
QPushButton#Primary {{
    border: none; border-radius: 10px; padding: 11px 16px; font-size: 12pt; font-weight: 700; color: white;
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 {ACCENT}, stop:1 {ACCENT2});
}}
QPushButton#Primary:hover {{ background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #9b74ff, stop:1 #ff78b8); }}
QPushButton#Primary:disabled {{ background: #3a3550; color: #8d88a3; }}
QPushButton#Danger {{
    border: none; border-radius: 10px; padding: 11px 16px; font-size: 12pt; font-weight: 700; color: white;
    background: #b8435f;
}}
QPushButton#Chip {{ padding: 4px 10px; border-radius: 12px; font-size: 9pt; }}
QPushButton#Flat {{ background: transparent; border: none; padding: 4px 8px; color: {TEXT2}; }}
QPushButton#Flat:hover {{ color: {TEXT}; background: #262634; border-radius: 6px; }}

QToolButton {{ background: transparent; border: none; border-radius: 6px; padding: 4px; }}
QToolButton:hover {{ background: #2a2a3b; }}
QToolButton:checked {{ background: #3a2f66; }}

QCheckBox {{ spacing: 6px; }}
QCheckBox::indicator {{ width: 16px; height: 16px; border-radius: 4px; border: 1px solid {BORDER}; background: {PANEL2}; }}
QCheckBox::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; }}
QRadioButton::indicator {{ width: 14px; height: 14px; border-radius: 7px; border: 1px solid {BORDER}; background: {PANEL2}; }}
QRadioButton::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; }}

QProgressBar {{ background: {PANEL2}; border: none; border-radius: 4px; height: 8px; text-align: center; color: transparent; }}
QProgressBar::chunk {{ border-radius: 4px; background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {ACCENT}, stop:1 {ACCENT2}); }}

QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: #3a3a50; border-radius: 4px; min-height: 30px; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: #3a3a50; border-radius: 4px; min-width: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}

QListWidget {{ background: transparent; border: none; outline: 0; }}
QListWidget::item {{ border-radius: 8px; padding: 2px; }}
QListWidget::item:selected {{ background: #2f2850; }}
QListWidget::item:hover {{ background: #262634; }}

QTableWidget {{ background: {PANEL}; border: 1px solid {BORDER}; border-radius: 8px; gridline-color: {BORDER}; }}
QTableWidget::item:selected {{ background: #2f2850; }}
QHeaderView::section {{ background: {PANEL2}; color: {TEXT2}; border: none; padding: 6px; font-weight: 600; }}

QTabWidget::pane {{ border: 1px solid {BORDER}; border-radius: 8px; top: -1px; background: {PANEL}; }}
QTabBar::tab {{ background: transparent; color: {TEXT2}; padding: 8px 16px; border: none; }}
QTabBar::tab:selected {{ color: {TEXT}; border-bottom: 2px solid {ACCENT}; }}

QMenu {{ background: {PANEL2}; border: 1px solid {BORDER}; padding: 4px; }}
QMenu::item {{ padding: 6px 22px; border-radius: 5px; }}
QMenu::item:selected {{ background: {ACCENT}; }}
QMenu::separator {{ height: 1px; background: {BORDER}; margin: 4px 8px; }}

QSlider::groove:horizontal {{ height: 4px; background: {PANEL2}; border-radius: 2px; }}
QSlider::handle:horizontal {{ width: 14px; height: 14px; margin: -6px 0; border-radius: 7px; background: {ACCENT}; }}
QSlider::sub-page:horizontal {{ background: {ACCENT}; border-radius: 2px; }}

QSplitter::handle {{ background: {BG}; }}
QStatusBar {{ background: {PANEL}; color: {TEXT2}; border-top: 1px solid {BORDER}; }}
QStatusBar QLabel {{ color: {TEXT2}; padding: 0 6px; }}
"""
