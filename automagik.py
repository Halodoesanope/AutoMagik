#!/usr/bin/env python3
import sys
import re
import json
import getpass
import configparser
import subprocess
from pathlib import Path

from PySide6.QtCore import Qt, QSize, QTimer
from PySide6.QtGui import QIcon, QPixmap, QCloseEvent
from PySide6.QtWidgets import (
    QApplication,
    QMainWindow,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QCheckBox,
    QSpinBox,
    QPushButton,
    QMessageBox,
    QLineEdit,
    QFormLayout,
    QSplitter,
    QInputDialog,
    QFileDialog,
    QFrame,
    QComboBox,
    QStackedWidget
)

CONFIG_DIR = Path.home() / ".config" / "automagik"
CONFIG_PATH = CONFIG_DIR / "profiles.json"
ICON_PATH = CONFIG_DIR / "Automagikbig.png"
FALLBACK_ICON_PATH = CONFIG_DIR / "AutoMagik.png"
DEFAULT_COUNTDOWN_SECONDS = 10

CATEGORY_MAP = {
    "apps": "Applications",
    "categories": "Categories",
    "devices": "Devices",
    "emblems": "Emblems",
    "places": "Places",
    "status": "Status",
    "actions": "Actions",
    "mimetypes": "File Types"
}

FALLBACK_ICONS_BY_CATEGORY = {
    "Applications": [
        "applications-system", "applications-development", "applications-internet",
        "applications-multimedia", "applications-graphics", "applications-games",
        "applications-office", "applications-science", "applications-utilities",
        "utilities-terminal", "konsole", "code", "text-editor", "kate",
        "web-browser", "internet-web-browser", "internet-mail", "internet-chat",
        "multimedia-video-player", "multimedia-audio-player"
    ],
    "Categories": [
        "preferences-desktop", "preferences-system", "applications-other",
        "applications-education", "preferences-other"
    ],
    "Devices": [
        "computer", "laptop", "audio-headphones", "audio-speakers",
        "camera-video", "camera-photo", "drive-harddisk", "network-wireless",
        "network-workgroup", "input-gaming", "input-keyboard", "input-mouse"
    ],
    "Emblems": [
        "emblem-favorite", "emblem-music", "emblem-photos", "emblem-documents",
        "emblem-downloads", "emblem-important", "emblem-default", "emblem-readonly"
    ],
    "Places": [
        "folder", "folder-documents", "folder-downloads", "folder-music",
        "folder-pictures", "folder-videos", "user-home", "user-desktop", "user-trash"
    ],
    "Status": [
        "security-high", "battery", "dialog-information", "dialog-warning",
        "appointment-soon", "weather-clear"
    ],
    "Actions": [
        "system-run", "exec", "media-playback-start", "bookmark-new",
        "appointment-new", "edit-find", "view-calendar"
    ]
}

DESKTOP_CATEGORY_RULES = [
    ({"Development", "IDE", "GUIDesigner", "Profiling", "RevisionControl", "Debugger", "Building"}, "Development"),
    ({"Network", "WebBrowser", "Email", "Chat", "InstantMessaging", "IRCClient", "FileTransfer", "P2P", "RemoteAccess", "News", "Feed"}, "Internet"),
    ({"AudioVideo", "Audio", "Video", "Music", "Player", "Recorder", "Midi", "Mixer", "Sequencer", "Tuner"}, "Multimedia"),
    ({"Graphics", "2DGraphics", "3DGraphics", "Photography", "RasterGraphics", "VectorGraphics", "Scanning", "OCR", "Viewer"}, "Graphics"),
    ({"Office", "WordProcessor", "Spreadsheet", "Presentation", "Calendar", "ContactManagement", "Database", "Email", "Finance", "Chart"}, "Office"),
    ({"Game", "ActionGame", "AdventureGame", "ArcadeGame", "BoardGame", "CardGame", "Emulator", "KidsGame", "LogicGame", "RolePlaying", "Shooter", "Simulation", "SportsGame", "StrategyGame"}, "Games"),
    ({"System", "Monitor", "Security", "Filesystem", "PackageManager", "Settings", "DesktopSettings", "HardwareSettings", "TerminalEmulator"}, "System"),
    ({"Utility", "Accessibility", "Archiving", "Calculator", "Clock", "Compression", "FileManager", "TextEditor"}, "Utilities"),
    ({"Education", "Science", "Math", "Astronomy", "Biology", "Chemistry", "Physics", "Geology", "Engineering", "ArtificialIntelligence"}, "Education & Science"),
]

ORDERED_APP_CATEGORIES = [
    "Internet",
    "Development",
    "Multimedia",
    "Graphics",
    "Office",
    "Games",
    "Utilities",
    "System",
    "Education & Science",
    "Flatpak",
    "Other"
]


def classify_desktop_category(raw_categories: str, is_flatpak: bool) -> str:
    tokens = {tok.strip() for tok in raw_categories.split(";") if tok.strip()}
    for token_set, label in DESKTOP_CATEGORY_RULES:
        if tokens & token_set:
            return label
    if is_flatpak:
        return "Flatpak"
    return "Other"


def discover_categorized_icons() -> dict[str, list[str]]:
    theme_name = QIcon.themeName()
    search_paths = [Path(p) for p in QIcon.themeSearchPaths()]

    standard_paths = [
        Path.home() / ".local/share/icons",
        Path.home() / ".icons",
        Path("/usr/share/icons"),
        Path("/usr/local/share/icons")
    ]
    for sp in standard_paths:
        if sp not in search_paths and sp.exists():
            search_paths.append(sp)

    target_themes = []
    for t in [theme_name, "breeze", "breeze-dark", "hicolor"]:
        if t and t not in target_themes:
            target_themes.append(t)

    categorized_sets: dict[str, set[str]] = {
        label: set(icons) for label, icons in FALLBACK_ICONS_BY_CATEGORY.items()
    }
    for label in CATEGORY_MAP.values():
        categorized_sets.setdefault(label, set())

    valid_exts = {".svg", ".png", ".xpm"}
    known_contexts = set(CATEGORY_MAP.keys())

    for base_dir in search_paths:
        for theme in target_themes:
            theme_dir = base_dir / theme
            if not theme_dir.is_dir():
                continue

            for file_path in theme_dir.rglob("*"):
                if file_path.suffix.lower() not in valid_exts:
                    continue

                stem = file_path.stem
                if stem.endswith("-symbolic"):
                    continue

                parts = file_path.relative_to(theme_dir).parts[:-1]
                matched_context = next((p for p in parts if p in known_contexts), None)
                if matched_context:
                    friendly_cat = CATEGORY_MAP[matched_context]
                    categorized_sets[friendly_cat].add(stem)

    return {
        cat: sorted(names)
        for cat, names in categorized_sets.items()
        if names
    }


def discover_installed_apps() -> list[dict]:
    app_dirs = [
        Path.home() / ".local/share/applications",
        Path("/usr/share/applications"),
        Path("/usr/local/share/applications"),
        Path.home() / ".local/share/flatpak/exports/share/applications",
        Path("/var/lib/flatpak/exports/share/applications")
    ]

    apps_by_name: dict[str, dict] = {}
    field_code_re = re.compile(r"\s+%[fFuUdDnNickvm]")

    for app_dir in app_dirs:
        if not app_dir.is_dir():
            continue

        is_flatpak_dir = "flatpak" in str(app_dir)

        for desktop_file in app_dir.rglob("*.desktop"):
            parser = configparser.ConfigParser(interpolation=None, strict=False)
            try:
                parser.read(desktop_file, encoding="utf-8")
            except Exception:
                continue

            if "Desktop Entry" not in parser:
                continue

            entry = parser["Desktop Entry"]
            if entry.get("Type", "") != "Application":
                continue
            if entry.get("NoDisplay", "false").lower() == "true":
                continue
            if entry.get("Hidden", "false").lower() == "true":
                continue

            name = entry.get("Name", "").strip()
            raw_exec = entry.get("Exec", "").strip()
            if not name or not raw_exec:
                continue

            clean_exec = field_code_re.sub("", raw_exec).replace("%%", "%").strip()
            if not clean_exec:
                continue

            icon = entry.get("Icon", "exec").strip()
            comment = entry.get("Comment", "").strip()
            raw_cats = entry.get("Categories", "")
            category = classify_desktop_category(raw_cats, is_flatpak_dir or ("flatpak run" in clean_exec))

            if name not in apps_by_name or str(app_dir).startswith(str(Path.home())):
                apps_by_name[name] = {
                    "name": name,
                    "exec": clean_exec,
                    "icon": icon,
                    "comment": comment,
                    "category": category
                }

    return sorted(apps_by_name.values(), key=lambda a: a["name"].lower())


class BreadcrumbBar(QFrame):
    def __init__(self, on_navigate, parent=None):
        super().__init__(parent)
        self.on_navigate = on_navigate
        self.is_dirty = False
        self.setObjectName("breadcrumbBar")
        self.setStyleSheet("""
            QFrame#breadcrumbBar {
                background-color: rgba(255, 255, 255, 0.04);
                border-radius: 6px;
            }
        """)

        self.layout = QHBoxLayout(self)
        self.layout.setContentsMargins(10, 6, 10, 6)
        self.layout.setSpacing(4)

        self.home_btn = QPushButton("AutoMagik")
        self.home_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.home_btn.clicked.connect(lambda: self.on_navigate("launcher"))
        self.layout.addWidget(self.home_btn)

        self.sep1 = QLabel("/")
        self.sep1.setStyleSheet("color: #888;")
        self.layout.addWidget(self.sep1)

        self.editor_btn = QPushButton("Edit Profiles")
        self.editor_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.editor_btn.clicked.connect(lambda: self.on_navigate("editor"))
        self.layout.addWidget(self.editor_btn)

        self.sep2 = QLabel("/")
        self.sep2.setStyleSheet("color: #888;")
        self.layout.addWidget(self.sep2)

        self.current_label = QLabel()
        self.current_label.setStyleSheet("font-weight: bold;")
        self.layout.addWidget(self.current_label)

        self.layout.addStretch()

        self.hide()

    def set_dirty(self, dirty: bool):
        self.is_dirty = dirty
        self.editor_btn.setText("Edit Profiles *" if dirty else "Edit Profiles")

    def _style_link_button(self, btn: QPushButton, active_root: bool):
        if active_root:
            btn.setEnabled(False)
            btn.setStyleSheet("""
                QPushButton {
                    border: none;
                    background: transparent;
                    font-weight: bold;
                    padding: 2px 4px;
                }
            """)
        else:
            btn.setEnabled(True)
            btn.setStyleSheet("""
                QPushButton {
                    border: none;
                    background: transparent;
                    color: #9bb8ff;
                    padding: 2px 4px;
                }
                QPushButton:hover {
                    text-decoration: underline;
                }
            """)

    def set_path(self, view_key: str, sub_page_name: str | None = None):
        if view_key == "launcher":
            self.hide()
            return

        self.show()
        self.editor_btn.setText("Edit Profiles *" if self.is_dirty else "Edit Profiles")
        if view_key == "editor":
            self._style_link_button(self.home_btn, active_root=False)
            self.sep1.show()
            self.editor_btn.show()
            self._style_link_button(self.editor_btn, active_root=True)
            self.sep2.hide()
            self.current_label.hide()
        else:
            self._style_link_button(self.home_btn, active_root=False)
            self.sep1.show()
            self.editor_btn.show()
            self._style_link_button(self.editor_btn, active_root=False)
            self.sep2.show()
            self.current_label.setText(sub_page_name or "")
            self.current_label.show()


class IconPickerView(QWidget):
    _cached_categorized_icons: dict[str, list[str]] | None = None

    def __init__(self, on_selected, on_cancel, parent=None):
        super().__init__(parent)
        self.on_selected = on_selected
        self.on_cancel = on_cancel
        self.selected_icon = ""

        if IconPickerView._cached_categorized_icons is None:
            IconPickerView._cached_categorized_icons = discover_categorized_icons()
        self.categorized_icons = IconPickerView._cached_categorized_icons

        all_set = set()
        for icons in self.categorized_icons.values():
            all_set.update(icons)
        self.all_icons = sorted(all_set)

        self.init_ui()

    def init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        top_layout = QHBoxLayout()
        top_layout.setSpacing(8)

        self.category_combo = QComboBox()
        self.category_combo.addItem(f"All Categories ({len(self.all_icons)})", "ALL")

        ordered_cats = [
            "Applications", "Categories", "Devices", "Emblems",
            "Places", "Status", "Actions", "File Types"
        ]
        for cat in ordered_cats:
            if cat in self.categorized_icons:
                count = len(self.categorized_icons[cat])
                self.category_combo.addItem(f"{cat} ({count})", cat)

        self.category_combo.currentIndexChanged.connect(self.refresh_icons)
        top_layout.addWidget(self.category_combo)

        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Filter icons by name...")
        self.search_input.setClearButtonEnabled(True)
        self.search_input.textChanged.connect(self.refresh_icons)
        top_layout.addWidget(self.search_input, stretch=1)

        browse_btn = QPushButton("Custom Image...")
        browse_btn.setIcon(QIcon.fromTheme("document-open"))
        browse_btn.clicked.connect(self.browse_custom_file)
        top_layout.addWidget(browse_btn)

        layout.addLayout(top_layout)

        self.icon_list = QListWidget()
        self.icon_list.setViewMode(QListWidget.ViewMode.IconMode)
        self.icon_list.setIconSize(QSize(36, 36))
        self.icon_list.setGridSize(QSize(104, 80))
        self.icon_list.setUniformItemSizes(True)
        self.icon_list.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.icon_list.setWordWrap(True)
        self.icon_list.setMovement(QListWidget.Movement.Static)
        self.icon_list.currentItemChanged.connect(self.on_selection_changed)
        self.icon_list.itemDoubleClicked.connect(self.on_item_double_clicked)
        layout.addWidget(self.icon_list, stretch=1)

        btn_layout = QHBoxLayout()
        self.selected_label = QLabel("Selected: None")
        self.selected_label.setStyleSheet("color: #888;")
        btn_layout.addWidget(self.selected_label)

        btn_layout.addStretch()

        back_btn = QPushButton("Back")
        back_btn.clicked.connect(self.on_cancel)
        btn_layout.addWidget(back_btn)

        select_btn = QPushButton("Use Icon")
        select_btn.setDefault(True)
        select_btn.setStyleSheet("font-weight: bold;")
        select_btn.clicked.connect(self.confirm_selection)
        btn_layout.addWidget(select_btn)

        layout.addLayout(btn_layout)

    def load_icon(self, current_icon: str):
        self.selected_icon = current_icon
        self.selected_label.setText(f"Selected: {self.selected_icon or 'None'}")
        self.search_input.clear()

        self.category_combo.blockSignals(True)
        self.category_combo.setCurrentIndex(0)
        if current_icon:
            for cat, icons in self.categorized_icons.items():
                if current_icon in icons:
                    idx = self.category_combo.findData(cat)
                    if idx >= 0:
                        self.category_combo.setCurrentIndex(idx)
                    break
        self.category_combo.blockSignals(False)

        self.refresh_icons()

    def refresh_icons(self):
        self.icon_list.setUpdatesEnabled(False)
        self.icon_list.clear()

        selected_cat = self.category_combo.currentData()
        query = self.search_input.text().strip().lower()

        if selected_cat == "ALL":
            source_icons = self.all_icons
        else:
            source_icons = self.categorized_icons.get(selected_cat, [])

        limit = 350 if (selected_cat == "ALL" and not query) else 1000
        count = 0

        for icon_name in source_icons:
            if query and query not in icon_name.lower():
                continue

            icon = QIcon.fromTheme(icon_name)
            if icon.isNull():
                continue

            item = QListWidgetItem(icon, icon_name)
            item.setData(Qt.UserRole, icon_name)
            item.setToolTip(icon_name)
            self.icon_list.addItem(item)

            if icon_name == self.selected_icon:
                self.icon_list.setCurrentItem(item)

            count += 1
            if count >= limit:
                break

        self.icon_list.setUpdatesEnabled(True)

    def on_selection_changed(self, current: QListWidgetItem, _previous):
        if current:
            self.selected_icon = current.data(Qt.UserRole)
            self.selected_label.setText(f"Selected: {self.selected_icon}")

    def on_item_double_clicked(self, item: QListWidgetItem):
        self.selected_icon = item.data(Qt.UserRole)
        self.on_selected(self.selected_icon)

    def browse_custom_file(self):
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "Select Custom Icon Image",
            str(Path.home()),
            "Image Files (*.png *.svg *.xpm *.jpg *.ico);;All Files (*)"
        )
        if file_path:
            self.selected_icon = file_path
            self.on_selected(self.selected_icon)

    def confirm_selection(self):
        current = self.icon_list.currentItem()
        if current:
            self.selected_icon = current.data(Qt.UserRole)
        if self.selected_icon:
            self.on_selected(self.selected_icon)
        else:
            self.on_cancel()


class AppPickerView(QWidget):
    _cached_apps: list[dict] | None = None

    def __init__(self, on_confirmed, on_cancel, parent=None):
        super().__init__(parent)
        self.on_confirmed = on_confirmed
        self.on_cancel = on_cancel
        self.edit_index: int | None = None
        self.selected_command = ""

        if AppPickerView._cached_apps is None:
            AppPickerView._cached_apps = discover_installed_apps()
        self.all_apps = AppPickerView._cached_apps

        self.apps_by_category: dict[str, list[dict]] = {}
        for app_info in self.all_apps:
            cat = app_info.get("category", "Other")
            self.apps_by_category.setdefault(cat, []).append(app_info)

        self.init_ui()

    def init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        top_layout = QHBoxLayout()
        top_layout.setSpacing(8)

        self.category_combo = QComboBox()
        self.category_combo.addItem(f"All Categories ({len(self.all_apps)})", "ALL")

        for cat in ORDERED_APP_CATEGORIES:
            if cat in self.apps_by_category:
                count = len(self.apps_by_category[cat])
                self.category_combo.addItem(f"{cat} ({count})", cat)

        for cat in sorted(self.apps_by_category.keys()):
            if cat not in ORDERED_APP_CATEGORIES:
                count = len(self.apps_by_category[cat])
                self.category_combo.addItem(f"{cat} ({count})", cat)

        self.category_combo.currentIndexChanged.connect(self.populate_apps)
        top_layout.addWidget(self.category_combo)

        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Search installed applications...")
        self.search_input.setClearButtonEnabled(True)
        self.search_input.textChanged.connect(self.populate_apps)
        top_layout.addWidget(self.search_input, stretch=1)

        browse_btn = QPushButton("Browse Binary / Script...")
        browse_btn.setIcon(QIcon.fromTheme("document-open"))
        browse_btn.clicked.connect(self.browse_executable)
        top_layout.addWidget(browse_btn)

        layout.addLayout(top_layout)

        self.app_list = QListWidget()
        self.app_list.setIconSize(QSize(28, 28))
        self.app_list.currentItemChanged.connect(self.on_app_selected)
        self.app_list.itemDoubleClicked.connect(self.on_app_double_clicked)
        layout.addWidget(self.app_list, stretch=1)

        form_frame = QFrame()
        form_frame.setObjectName("argsPanel")
        form_frame.setStyleSheet("""
            QFrame#argsPanel {
                background-color: rgba(255, 255, 255, 0.05);
                border-radius: 6px;
            }
        """)
        form_layout = QFormLayout(form_frame)
        form_layout.setContentsMargins(12, 10, 12, 10)
        form_layout.setSpacing(8)

        self.cmd_input = QLineEdit()
        self.cmd_input.setPlaceholderText("Select an app above or enter executable path...")
        form_layout.addRow("Command:", self.cmd_input)

        self.args_input = QLineEdit()
        self.args_input.setPlaceholderText("Optional arguments (e.g., --incognito, --fullscreen, ~/project)")
        form_layout.addRow("Launch Arguments:", self.args_input)

        layout.addWidget(form_frame)

        btn_layout = QHBoxLayout()
        btn_layout.addStretch()

        back_btn = QPushButton("Back")
        back_btn.clicked.connect(self.on_cancel)
        btn_layout.addWidget(back_btn)

        self.confirm_btn = QPushButton("Add to Profile")
        self.confirm_btn.setDefault(True)
        self.confirm_btn.setStyleSheet("font-weight: bold;")
        self.confirm_btn.clicked.connect(self.confirm_selection)
        btn_layout.addWidget(self.confirm_btn)

        layout.addLayout(btn_layout)

    def load_app(self, initial_cmd: str = "", initial_args: str = "", edit_index: int | None = None):
        self.edit_index = edit_index
        self.selected_command = initial_cmd
        self.search_input.clear()

        if edit_index is not None:
            self.confirm_btn.setText("Save Changes")
        else:
            self.confirm_btn.setText("Add to Profile")

        self.category_combo.blockSignals(True)
        self.category_combo.setCurrentIndex(0)
        if initial_cmd:
            for app_info in self.all_apps:
                if initial_cmd == app_info["exec"] or initial_cmd.startswith(app_info["exec"] + " "):
                    idx = self.category_combo.findData(app_info["category"])
                    if idx >= 0:
                        self.category_combo.setCurrentIndex(idx)
                    break
        self.category_combo.blockSignals(False)

        self.populate_apps()
        self.cmd_input.setText(initial_cmd)
        self.args_input.setText(initial_args)

    def resolve_app_icon(self, icon_spec: str) -> QIcon:
        if not icon_spec:
            return QIcon.fromTheme("exec")
        path = Path(icon_spec).expanduser()
        if path.is_absolute() and path.exists():
            return QIcon(str(path))
        return QIcon.fromTheme(icon_spec, QIcon.fromTheme("exec"))

    def populate_apps(self):
        self.app_list.blockSignals(True)
        self.app_list.setUpdatesEnabled(False)
        self.app_list.clear()

        selected_cat = self.category_combo.currentData()
        query = self.search_input.text().strip().lower()

        if selected_cat == "ALL":
            source_apps = self.all_apps
        else:
            source_apps = self.apps_by_category.get(selected_cat, [])

        for app_info in source_apps:
            name = app_info["name"]
            exec_cmd = app_info["exec"]
            comment = app_info["comment"]
            cat = app_info["category"]

            if query and (
                query not in name.lower()
                and query not in exec_cmd.lower()
                and query not in comment.lower()
                and query not in cat.lower()
            ):
                continue

            if selected_cat == "ALL":
                display = f"{name}  [{cat}]  ({exec_cmd})"
            else:
                display = f"{name}  ({exec_cmd})"

            item = QListWidgetItem(self.resolve_app_icon(app_info["icon"]), display)
            tooltip_lines = [f"{name} ({cat})"]
            if comment:
                tooltip_lines.append(comment)
            tooltip_lines.append(f"Command: {exec_cmd}")
            item.setToolTip("\n".join(tooltip_lines))
            item.setData(Qt.UserRole, app_info)
            self.app_list.addItem(item)

            if self.selected_command and exec_cmd == self.selected_command:
                self.app_list.setCurrentItem(item)

        self.app_list.setUpdatesEnabled(True)
        self.app_list.blockSignals(False)

    def on_app_selected(self, current: QListWidgetItem, _previous):
        if current:
            app_info = current.data(Qt.UserRole)
            self.cmd_input.setText(app_info["exec"])

    def on_app_double_clicked(self, item: QListWidgetItem):
        app_info = item.data(Qt.UserRole)
        self.cmd_input.setText(app_info["exec"])
        self.confirm_selection()

    def browse_executable(self):
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "Select Executable or Script",
            str(Path.home()),
            "All Files (*)"
        )
        if file_path:
            formatted = f'"{file_path}"' if " " in file_path else file_path
            self.cmd_input.setText(formatted)

    def confirm_selection(self):
        cmd = self.cmd_input.text().strip()
        if not cmd:
            QMessageBox.warning(self, "Missing Application", "Please select an application or enter a command.")
            return
        args = self.args_input.text().strip()
        full_cmd = f"{cmd} {args}".strip() if args else cmd
        self.on_confirmed(full_cmd, self.edit_index)


class ProfileEditorView(QWidget):
    def __init__(
        self,
        on_open_icon_picker,
        on_open_app_picker,
        on_saved_and_back,
        on_cancel,
        on_dirty_changed=None,
        parent=None
    ):
        super().__init__(parent)
        self.on_open_icon_picker = on_open_icon_picker
        self.on_open_app_picker = on_open_app_picker
        self.on_saved_and_back = on_saved_and_back
        self.on_cancel = on_cancel
        self.on_dirty_changed = on_dirty_changed

        self.config_path: Path | None = None
        self.profiles_data_raw: dict = {}
        self.profiles: list[dict] = []
        self._saved_snapshot: list[dict] = []

        self.init_ui()

    def load_config(self, profiles_data_raw: dict, config_path: Path):
        self.config_path = config_path
        self.profiles_data_raw = profiles_data_raw
        self.profiles = json.loads(json.dumps(profiles_data_raw.get("profiles", [])))
        self._saved_snapshot = json.loads(json.dumps(self.profiles))
        self.populate_profile_list()
        if self.profile_list.count() > 0:
            self.profile_list.setCurrentRow(0)
        else:
            self.clear_form()
        self._refresh_dirty_state()

    def has_unsaved_changes(self) -> bool:
        return self.profiles != self._saved_snapshot

    def _refresh_dirty_state(self):
        dirty = self.has_unsaved_changes()
        if self.on_dirty_changed:
            self.on_dirty_changed(dirty)

    def confirm_discard_if_dirty(self) -> bool:
        if not self.has_unsaved_changes():
            return True

        box = QMessageBox(self)
        box.setWindowTitle("Unsaved Changes")
        box.setIcon(QMessageBox.Icon.Warning)
        box.setText("You have unsaved changes in Edit Profiles.")
        box.setInformativeText("Do you want to save your changes before leaving?")
        save_btn = box.addButton("Save && Leave", QMessageBox.ButtonRole.AcceptRole)
        discard_btn = box.addButton("Discard Changes", QMessageBox.ButtonRole.DestructiveRole)
        cancel_btn = box.addButton("Stay", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(save_btn)
        box.exec()

        clicked = box.clickedButton()
        if clicked == save_btn:
            return self.write_config_to_disk()
        if clicked == discard_btn:
            return True
        return False

    def handle_cancel_request(self):
        if self.confirm_discard_if_dirty():
            self.on_cancel()

    def init_ui(self):
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(0, 0, 0, 0)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setHandleWidth(12)
        splitter.setStyleSheet("""
            QSplitter::handle {
                background: transparent;
            }
        """)

        left_widget = QWidget()
        left_layout = QVBoxLayout(left_widget)
        left_layout.setContentsMargins(0, 0, 4, 0)

        left_layout.addWidget(QLabel("<b>Profiles:</b>"))
        self.profile_list = QListWidget()
        self.profile_list.setIconSize(QSize(22, 22))
        self.profile_list.setDragDropMode(QListWidget.DragDropMode.InternalMove)
        self.profile_list.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.profile_list.setSelectionMode(QListWidget.SelectionMode.SingleSelection)
        self.profile_list.currentRowChanged.connect(self.on_profile_selected)
        self.profile_list.model().rowsMoved.connect(self.on_profiles_reordered_by_drag)
        left_layout.addWidget(self.profile_list)

        profile_btn_layout = QHBoxLayout()
        self.add_profile_btn = QPushButton("Add")
        self.add_profile_btn.clicked.connect(self.add_profile)
        profile_btn_layout.addWidget(self.add_profile_btn)

        self.remove_profile_btn = QPushButton("Remove")
        self.remove_profile_btn.clicked.connect(self.remove_profile)
        profile_btn_layout.addWidget(self.remove_profile_btn)

        profile_btn_layout.addStretch()

        self.move_up_btn = QPushButton("▲")
        self.move_up_btn.setFixedWidth(30)
        self.move_up_btn.setToolTip("Move Profile Up")
        self.move_up_btn.clicked.connect(lambda: self.move_profile(-1))
        profile_btn_layout.addWidget(self.move_up_btn)

        self.move_down_btn = QPushButton("▼")
        self.move_down_btn.setFixedWidth(30)
        self.move_down_btn.setToolTip("Move Profile Down")
        self.move_down_btn.clicked.connect(lambda: self.move_profile(1))
        profile_btn_layout.addWidget(self.move_down_btn)

        left_layout.addLayout(profile_btn_layout)
        splitter.addWidget(left_widget)

        sep_container = QWidget()
        sep_layout = QHBoxLayout(sep_container)
        sep_layout.setContentsMargins(4, 2, 4, 2)
        sep_line = QFrame()
        sep_line.setFrameShape(QFrame.Shape.VLine)
        sep_line.setFrameShadow(QFrame.Shadow.Plain)
        sep_line.setStyleSheet("color: rgba(255, 255, 255, 0.14);")
        sep_layout.addWidget(sep_line)
        splitter.addWidget(sep_container)

        right_widget = QWidget()
        right_layout = QVBoxLayout(right_widget)
        right_layout.setContentsMargins(4, 0, 0, 0)

        form_layout = QFormLayout()

        self.name_input = QLineEdit()
        self.name_input.textChanged.connect(self.update_current_profile_data)
        form_layout.addRow("Name:", self.name_input)

        self.desc_input = QLineEdit()
        self.desc_input.textChanged.connect(self.update_current_profile_data)
        form_layout.addRow("Description:", self.desc_input)

        icon_layout = QHBoxLayout()
        icon_layout.setSpacing(8)

        self.icon_preview = QLabel()
        self.icon_preview.setFixedSize(28, 28)
        self.icon_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon_layout.addWidget(self.icon_preview)

        self.icon_input = QLineEdit()
        self.icon_input.setPlaceholderText("Icon theme name or file path")
        self.icon_input.textChanged.connect(self.on_icon_text_changed)
        icon_layout.addWidget(self.icon_input)

        self.icon_select_btn = QPushButton("Select Icon...")
        self.icon_select_btn.clicked.connect(self.request_icon_picker)
        icon_layout.addWidget(self.icon_select_btn)

        form_layout.addRow("Icon:", icon_layout)

        self.default_checkbox = QCheckBox("Set as Default Profile")
        self.default_checkbox.toggled.connect(self.on_default_toggled)
        form_layout.addRow("", self.default_checkbox)

        right_layout.addLayout(form_layout)

        right_layout.addWidget(QLabel("<b>Applications to Launch:</b>"))
        self.commands_list = QListWidget()
        self.commands_list.setIconSize(QSize(22, 22))
        self.commands_list.itemDoubleClicked.connect(self.edit_selected_app)
        right_layout.addWidget(self.commands_list)

        cmd_btn_layout = QHBoxLayout()

        self.add_app_btn = QPushButton("Add App...")
        self.add_app_btn.setIcon(QIcon.fromTheme("list-add"))
        self.add_app_btn.clicked.connect(self.add_app_command)
        cmd_btn_layout.addWidget(self.add_app_btn)

        self.edit_app_btn = QPushButton("Edit Args / Cmd...")
        self.edit_app_btn.setIcon(QIcon.fromTheme("document-edit", QIcon.fromTheme("configure")))
        self.edit_app_btn.clicked.connect(self.edit_selected_app)
        cmd_btn_layout.addWidget(self.edit_app_btn)

        self.remove_app_btn = QPushButton("Remove")
        self.remove_app_btn.setIcon(QIcon.fromTheme("list-remove"))
        self.remove_app_btn.clicked.connect(self.remove_selected_app)
        cmd_btn_layout.addWidget(self.remove_app_btn)

        cmd_btn_layout.addStretch()

        right_layout.addLayout(cmd_btn_layout)

        splitter.addWidget(right_widget)
        splitter.setCollapsible(0, False)
        splitter.setCollapsible(1, False)
        splitter.setCollapsible(2, False)
        splitter.setSizes([230, 12, 470])
        main_layout.addWidget(splitter)

        btn_layout = QHBoxLayout()
        btn_layout.addStretch()

        back_btn = QPushButton("Back")
        back_btn.clicked.connect(self.handle_cancel_request)
        btn_layout.addWidget(back_btn)

        save_btn = QPushButton("Save Config")
        save_btn.setDefault(True)
        save_btn.setStyleSheet("font-weight: bold;")
        save_btn.clicked.connect(self.save_config)
        btn_layout.addWidget(save_btn)

        main_layout.addLayout(btn_layout)

    def set_icon_value(self, icon_spec: str):
        self.icon_input.setText(icon_spec)

    def apply_app_command(self, full_cmd: str, edit_index: int | None):
        label, icon = self.resolve_command_display(full_cmd)
        if edit_index is not None and 0 <= edit_index < self.commands_list.count():
            item = self.commands_list.item(edit_index)
            item.setText(label)
            item.setIcon(icon)
            item.setData(Qt.UserRole, full_cmd)
            item.setToolTip(full_cmd)
            self.commands_list.setCurrentRow(edit_index)
        else:
            item = QListWidgetItem(icon, label)
            item.setData(Qt.UserRole, full_cmd)
            item.setToolTip(full_cmd)
            self.commands_list.addItem(item)
            self.commands_list.setCurrentItem(item)

        self.update_current_profile_data()

    def resolve_icon(self, icon_spec: str) -> QIcon:
        if not icon_spec:
            return QIcon.fromTheme("exec")
        path = Path(icon_spec).expanduser()
        if path.is_absolute() and path.exists():
            return QIcon(str(path))
        return QIcon.fromTheme(icon_spec, QIcon.fromTheme("exec"))

    def resolve_command_display(self, cmd_str: str) -> tuple[str, QIcon]:
        if AppPickerView._cached_apps is None:
            AppPickerView._cached_apps = discover_installed_apps()

        sorted_apps = sorted(AppPickerView._cached_apps, key=lambda a: len(a["exec"]), reverse=True)
        for app_info in sorted_apps:
            base_exec = app_info["exec"]
            if cmd_str == base_exec:
                return f"{app_info['name']}  [{base_exec}]", self.resolve_icon(app_info["icon"])
            if cmd_str.startswith(base_exec + " "):
                args = cmd_str[len(base_exec) + 1:].strip()
                return f"{app_info['name']}  [{base_exec}]  (Args: {args})", self.resolve_icon(app_info["icon"])

        first_token = cmd_str.split()[0].strip('"') if cmd_str.split() else "exec"
        bin_name = Path(first_token).name
        return cmd_str, QIcon.fromTheme(bin_name, QIcon.fromTheme("application-x-executable", QIcon.fromTheme("exec")))

    def split_command_and_args(self, cmd_str: str) -> tuple[str, str]:
        if AppPickerView._cached_apps is None:
            AppPickerView._cached_apps = discover_installed_apps()

        sorted_apps = sorted(AppPickerView._cached_apps, key=lambda a: len(a["exec"]), reverse=True)
        for app_info in sorted_apps:
            base_exec = app_info["exec"]
            if cmd_str == base_exec:
                return base_exec, ""
            if cmd_str.startswith(base_exec + " "):
                return base_exec, cmd_str[len(base_exec) + 1:].strip()

        parts = cmd_str.split(" ", 1)
        return parts[0], (parts[1].strip() if len(parts) > 1 else "")

    def populate_commands_list(self, commands: list[str]):
        self.commands_list.clear()
        for cmd in commands:
            label, icon = self.resolve_command_display(cmd)
            item = QListWidgetItem(icon, label)
            item.setData(Qt.UserRole, cmd)
            item.setToolTip(cmd)
            self.commands_list.addItem(item)

    def update_icon_preview(self, icon_spec: str):
        icon = self.resolve_icon(icon_spec)
        self.icon_preview.setPixmap(icon.pixmap(24, 24))

    def populate_profile_list(self):
        self.profile_list.blockSignals(True)
        self.profile_list.clear()
        for prof in self.profiles:
            item_text = prof.get("name", "Unnamed Profile")
            if prof.get("default", False):
                item_text += " (Default)"
            item = QListWidgetItem(self.resolve_icon(prof.get("icon", "exec")), item_text)
            item.setData(Qt.UserRole, prof)
            self.profile_list.addItem(item)
        self.profile_list.blockSignals(False)

    def on_profiles_reordered_by_drag(self, *_args):
        reordered = []
        for i in range(self.profile_list.count()):
            prof = self.profile_list.item(i).data(Qt.UserRole)
            if prof is not None:
                reordered.append(prof)
        if len(reordered) == len(self.profiles):
            self.profiles = reordered
            self._refresh_dirty_state()

    def on_profile_selected(self, index):
        if index < 0 or index >= len(self.profiles):
            self.clear_form()
            return

        prof = self.profiles[index]
        self.block_form_signals(True)

        self.name_input.setText(prof.get("name", ""))
        self.desc_input.setText(prof.get("description", ""))
        icon_val = prof.get("icon", "exec")
        self.icon_input.setText(icon_val)
        self.update_icon_preview(icon_val)
        self.default_checkbox.setChecked(prof.get("default", False))
        self.populate_commands_list(prof.get("commands", []))

        self.block_form_signals(False)

    def block_form_signals(self, block: bool):
        self.name_input.blockSignals(block)
        self.desc_input.blockSignals(block)
        self.icon_input.blockSignals(block)
        self.default_checkbox.blockSignals(block)

    def clear_form(self):
        self.block_form_signals(True)
        self.name_input.clear()
        self.desc_input.clear()
        self.icon_input.clear()
        self.icon_preview.clear()
        self.default_checkbox.setChecked(False)
        self.commands_list.clear()
        self.block_form_signals(False)

    def on_icon_text_changed(self, text: str):
        self.update_icon_preview(text)
        self.update_current_profile_data()

    def update_current_profile_data(self):
        index = self.profile_list.currentRow()
        if index < 0 or index >= len(self.profiles):
            return

        prof = self.profiles[index]
        prof["name"] = self.name_input.text()
        prof["description"] = self.desc_input.text()
        prof["icon"] = self.icon_input.text()

        cmds = []
        for i in range(self.commands_list.count()):
            cmds.append(self.commands_list.item(i).data(Qt.UserRole))
        prof["commands"] = cmds

        item = self.profile_list.item(index)
        if item:
            item_text = prof["name"]
            if prof.get("default", False):
                item_text += " (Default)"
            item.setText(item_text)
            item.setIcon(self.resolve_icon(prof["icon"]))
            item.setData(Qt.UserRole, prof)

        self._refresh_dirty_state()

    def request_icon_picker(self):
        if self.profile_list.currentRow() < 0:
            return
        self.on_open_icon_picker(self.icon_input.text())

    def add_app_command(self):
        if self.profile_list.currentRow() < 0:
            return
        self.on_open_app_picker("", "", None)

    def edit_selected_app(self):
        row = self.commands_list.currentRow()
        if row < 0:
            return
        item = self.commands_list.item(row)
        existing_cmd = item.data(Qt.UserRole)
        base_cmd, args = self.split_command_and_args(existing_cmd)
        self.on_open_app_picker(base_cmd, args, row)

    def remove_selected_app(self):
        row = self.commands_list.currentRow()
        if row >= 0:
            self.commands_list.takeItem(row)
            self.update_current_profile_data()

    def move_profile(self, delta: int):
        row = self.profile_list.currentRow()
        new_row = row + delta
        if row < 0 or new_row < 0 or new_row >= len(self.profiles):
            return
        self.profiles[row], self.profiles[new_row] = self.profiles[new_row], self.profiles[row]
        self.populate_profile_list()
        self.profile_list.setCurrentRow(new_row)
        self._refresh_dirty_state()

    def on_default_toggled(self, checked: bool):
        index = self.profile_list.currentRow()
        if index < 0 or index >= len(self.profiles):
            return

        if checked:
            for i, p in enumerate(self.profiles):
                p["default"] = (i == index)
        else:
            self.profiles[index]["default"] = False

        self.populate_profile_list()
        self.profile_list.setCurrentRow(index)
        self._refresh_dirty_state()

    def add_profile(self):
        name, ok = QInputDialog.getText(self, "New Profile", "Enter profile name:")
        if ok and name.strip():
            new_id = name.lower().replace(" ", "_")
            new_profile = {
                "id": new_id,
                "name": name.strip(),
                "icon": "preferences-desktop",
                "description": "",
                "commands": []
            }
            self.profiles.append(new_profile)
            self.populate_profile_list()
            self.profile_list.setCurrentRow(len(self.profiles) - 1)
            self._refresh_dirty_state()

    def remove_profile(self):
        index = self.profile_list.currentRow()
        if index < 0 or index >= len(self.profiles):
            return

        prof_name = self.profiles[index].get("name", "this profile")
        reply = QMessageBox.question(
            self,
            "Confirm Deletion",
            f"Are you sure you want to delete profile '{prof_name}'?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )
        if reply == QMessageBox.StandardButton.Yes:
            del self.profiles[index]
            self.populate_profile_list()
            if self.profiles:
                self.profile_list.setCurrentRow(max(0, index - 1))
            else:
                self.clear_form()
            self._refresh_dirty_state()

    def write_config_to_disk(self) -> bool:
        if not self.config_path:
            return False
        self.profiles_data_raw["profiles"] = self.profiles
        try:
            with open(self.config_path, "w") as f:
                json.dump(self.profiles_data_raw, f, indent=2)
            self._saved_snapshot = json.loads(json.dumps(self.profiles))
            self._refresh_dirty_state()
            return True
        except Exception as e:
            QMessageBox.critical(self, "Save Error", f"Failed to save profile configuration:\n{e}")
            return False

    def save_config(self):
        if self.write_config_to_disk():
            self.on_saved_and_back()


class AutoMagikWindow(QMainWindow):
    def __init__(self, profiles_data, config_path):
        super().__init__()
        self.config_path = config_path
        self.profiles_data_raw = profiles_data
        self.profiles_data = profiles_data.get("profiles", [])

        self.countdown_duration = profiles_data.get("countdown_seconds", DEFAULT_COUNTDOWN_SECONDS)
        self.time_left = self.countdown_duration

        self.setWindowTitle("AutoMagik — Autostart Profile Selector")
        self.setMinimumSize(740, 560)

        self.set_app_icon()

        self.setWindowFlags(
            Qt.WindowType.Window |
            Qt.WindowType.WindowStaysOnTopHint
        )

        self.init_ui()

        if self.auto_launch_checkbox.isChecked():
            self.setup_timer()
        else:
            self.timer_label.setText("Auto-launch disabled.")

    def set_app_icon(self):
        if ICON_PATH.exists():
            self.setWindowIcon(QIcon(str(ICON_PATH)))
        elif FALLBACK_ICON_PATH.exists():
            self.setWindowIcon(QIcon(str(FALLBACK_ICON_PATH)))
        else:
            local_icon = Path(__file__).parent / "Automagikbig.png"
            if local_icon.exists():
                self.setWindowIcon(QIcon(str(local_icon)))

    def init_ui(self):
        central_widget = QWidget()
        self.setCentralWidget(central_widget)

        root_layout = QVBoxLayout(central_widget)
        root_layout.setSpacing(10)
        root_layout.setContentsMargins(14, 14, 14, 14)

        self.breadcrumb = BreadcrumbBar(on_navigate=self._navigate_from_breadcrumb)
        root_layout.addWidget(self.breadcrumb)

        self.stack = QStackedWidget()
        self.stack.currentChanged.connect(self._on_stack_changed)
        root_layout.addWidget(self.stack)

        self.launcher_page = self._build_launcher_page()
        self.stack.addWidget(self.launcher_page)

        self.editor_page = ProfileEditorView(
            on_open_icon_picker=self._open_icon_picker_view,
            on_open_app_picker=self._open_app_picker_view,
            on_saved_and_back=self._on_editor_saved_and_back,
            on_cancel=lambda: self._switch_page(0),
            on_dirty_changed=self.breadcrumb.set_dirty
        )
        self.stack.addWidget(self.editor_page)

        self.icon_picker_page = IconPickerView(
            on_selected=self._on_icon_picked,
            on_cancel=lambda: self._switch_page(1)
        )
        self.stack.addWidget(self.icon_picker_page)

        self.app_picker_page = AppPickerView(
            on_confirmed=self._on_app_confirmed,
            on_cancel=lambda: self._switch_page(1)
        )
        self.stack.addWidget(self.app_picker_page)

        self.populate_main_profile_list()
        self.update_launch_button_text()
        self._on_stack_changed(0)

    def _build_launcher_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setSpacing(12)
        layout.setContentsMargins(2, 4, 2, 2)

        header_layout = QHBoxLayout()
        header_layout.setSpacing(14)

        icon_label = QLabel()
        logo_pixmap = self.get_header_pixmap()
        if not logo_pixmap.isNull():
            icon_label.setPixmap(logo_pixmap.scaled(48, 48, Qt.KeepAspectRatio, Qt.SmoothTransformation))

        header_layout.addWidget(icon_label)

        text_layout = QVBoxLayout()
        text_layout.setSpacing(2)

        username = getpass.getuser().capitalize()
        title = QLabel(f"Welcome back, {username}!")
        title.setStyleSheet("font-size: 16pt; font-weight: bold;")
        text_layout.addWidget(title)

        subtitle = QLabel("Select your AutoMagik profile to launch session applications:")
        text_layout.addWidget(subtitle)

        header_layout.addLayout(text_layout)
        header_layout.addStretch()

        layout.addLayout(header_layout)

        content_layout = QHBoxLayout()
        content_layout.setSpacing(12)

        self.list_widget = QListWidget()
        self.list_widget.setIconSize(QSize(32, 32))
        self.list_widget.itemSelectionChanged.connect(self.on_profile_selection_changed)
        content_layout.addWidget(self.list_widget, stretch=1)

        desc_panel = QFrame()
        desc_panel.setObjectName("descPanel")
        desc_panel.setFrameShape(QFrame.Shape.NoFrame)
        desc_panel.setStyleSheet("""
            QFrame#descPanel {
                background-color: rgba(255, 255, 255, 0.05);
                border-radius: 6px;
            }
            QLabel {
                background: transparent;
                border: none;
            }
        """)

        desc_layout = QVBoxLayout(desc_panel)
        desc_layout.setContentsMargins(12, 12, 12, 12)
        desc_layout.setSpacing(8)

        desc_title = QLabel("Preset Description:")
        desc_title.setStyleSheet("font-size: 8.5pt; font-weight: bold; color: #aaa;")
        desc_layout.addWidget(desc_title)

        self.desc_display_label = QLabel("No profile selected.")
        self.desc_display_label.setWordWrap(True)
        self.desc_display_label.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.desc_display_label.setStyleSheet("font-size: 10pt; background: transparent;")
        desc_layout.addWidget(self.desc_display_label, stretch=1)

        content_layout.addWidget(desc_panel, stretch=1)

        layout.addLayout(content_layout)

        auto_launch_layout = QHBoxLayout()

        is_auto_enabled = self.profiles_data_raw.get("auto_launch_enabled", True)
        self.auto_launch_checkbox = QCheckBox("Enable auto-launch in:")
        self.auto_launch_checkbox.setChecked(is_auto_enabled)
        self.auto_launch_checkbox.toggled.connect(self.on_auto_launch_toggled)
        auto_launch_layout.addWidget(self.auto_launch_checkbox)

        self.spin_box = QSpinBox()
        self.spin_box.setRange(1, 60)
        self.spin_box.setSuffix("s")
        self.spin_box.setValue(self.countdown_duration)
        self.spin_box.setEnabled(is_auto_enabled)
        self.spin_box.valueChanged.connect(self.on_countdown_changed)
        auto_launch_layout.addWidget(self.spin_box)

        auto_launch_layout.addStretch()

        self.timer_label = QLabel()
        self.timer_label.setStyleSheet("color: #888; font-style: italic;")
        auto_launch_layout.addWidget(self.timer_label)

        layout.addLayout(auto_launch_layout)

        btn_layout = QHBoxLayout()

        self.edit_btn = QPushButton("Edit Profiles...")
        self.edit_btn.setIcon(QIcon.fromTheme("preferences-system", QIcon.fromTheme("configure")))
        self.edit_btn.clicked.connect(self.open_profile_editor)
        btn_layout.addWidget(self.edit_btn)

        btn_layout.addStretch()

        self.skip_btn = QPushButton("Skip All")
        self.skip_btn.clicked.connect(self.cancel_and_close)
        btn_layout.addWidget(self.skip_btn)

        self.launch_btn = QPushButton()
        self.launch_btn.setDefault(True)
        self.launch_btn.setStyleSheet("font-weight: bold;")
        self.launch_btn.clicked.connect(self.launch_profile)
        btn_layout.addWidget(self.launch_btn)

        layout.addLayout(btn_layout)
        return page

    def _switch_page(self, index: int):
        self.stack.setCurrentIndex(index)

    def _navigate_from_breadcrumb(self, target: str):
        if target == "launcher":
            if self.stack.currentIndex() == 1 and not self.editor_page.confirm_discard_if_dirty():
                return
            self._switch_page(0)
        elif target == "editor":
            self._switch_page(1)

    def _on_stack_changed(self, index: int):
        if index == 1:
            self.breadcrumb.set_path("editor")
        elif index == 2:
            self.breadcrumb.set_path("sub", "Select Icon")
        elif index == 3:
            sub_title = "Edit Application" if self.app_picker_page.edit_index is not None else "Select Application"
            self.breadcrumb.set_path("sub", sub_title)
        else:
            self.breadcrumb.set_path("launcher")

    def closeEvent(self, event: QCloseEvent):
        if self.stack.currentIndex() == 1 and not self.editor_page.confirm_discard_if_dirty():
            event.ignore()
            return
        self.stop_timer()
        super().closeEvent(event)

    def _open_icon_picker_view(self, current_icon: str):
        self.icon_picker_page.load_icon(current_icon)
        self._switch_page(2)

    def _open_app_picker_view(self, initial_cmd: str, initial_args: str, edit_index: int | None):
        self.app_picker_page.load_app(initial_cmd=initial_cmd, initial_args=initial_args, edit_index=edit_index)
        self._switch_page(3)

    def _on_icon_picked(self, icon_spec: str):
        self.editor_page.set_icon_value(icon_spec)
        self._switch_page(1)

    def _on_app_confirmed(self, full_cmd: str, edit_index: int | None):
        self.editor_page.apply_app_command(full_cmd, edit_index)
        self._switch_page(1)

    def _on_editor_saved_and_back(self):
        self.reload_config()
        self._switch_page(0)

    def get_header_pixmap(self) -> QPixmap:
        if ICON_PATH.exists():
            return QPixmap(str(ICON_PATH))
        if FALLBACK_ICON_PATH.exists():
            return QPixmap(str(FALLBACK_ICON_PATH))

        local_icon = Path(__file__).parent / "Automagikbig.png"
        if local_icon.exists():
            return QPixmap(str(local_icon))

        return QPixmap()

    def populate_main_profile_list(self):
        self.list_widget.clear()
        self.profiles_data = self.profiles_data_raw.get("profiles", [])

        default_row = 0
        for index, profile in enumerate(self.profiles_data):
            item = QListWidgetItem(profile.get("name", "Unnamed Profile"))

            icon_spec = profile.get("icon", "exec")
            icon = self.resolve_icon(icon_spec)
            item.setIcon(icon)

            item.setData(Qt.UserRole, profile)
            self.list_widget.addItem(item)

            if profile.get("default", False):
                default_row = index

        if self.list_widget.count() > 0:
            self.list_widget.setCurrentRow(default_row)

    def on_profile_selection_changed(self):
        self.stop_timer()
        current_item = self.list_widget.currentItem()
        if current_item:
            profile = current_item.data(Qt.UserRole)
            desc = profile.get("description", "").strip()
            if desc:
                self.desc_display_label.setText(desc)
            else:
                self.desc_display_label.setText("No description provided for this profile.")
        else:
            self.desc_display_label.setText("No profile selected.")

    def open_profile_editor(self):
        self.stop_timer()
        self.editor_page.load_config(self.profiles_data_raw, self.config_path)
        self._switch_page(1)

    def reload_config(self):
        try:
            with open(self.config_path, "r") as f:
                self.profiles_data_raw = json.load(f)
            self.populate_main_profile_list()
        except Exception as e:
            print(f"Failed to reload config: {e}", file=sys.stderr)

    def setup_timer(self):
        if hasattr(self, 'timer') and self.timer.isActive():
            self.timer.stop()

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.on_timer_tick)
        self.timer.start(1000)
        self.update_timer_display()

    def on_timer_tick(self):
        self.time_left -= 1
        if self.time_left <= 0:
            self.stop_timer()
            self.launch_profile()
        else:
            self.update_timer_display()

    def stop_timer(self):
        if hasattr(self, 'timer') and self.timer.isActive():
            self.timer.stop()
            self.update_launch_button_text()

    def on_auto_launch_toggled(self, checked: bool):
        self.spin_box.setEnabled(checked)
        self.save_config_key("auto_launch_enabled", checked)

        if checked:
            self.time_left = self.countdown_duration
            self.setup_timer()
        else:
            self.stop_timer()
            self.timer_label.setText("Auto-launch disabled.")
            self.update_launch_button_text()

    def on_countdown_changed(self, new_value: int):
        self.countdown_duration = new_value
        self.time_left = new_value
        self.save_config_key("countdown_seconds", new_value)

        if self.auto_launch_checkbox.isChecked():
            self.setup_timer()

    def save_config_key(self, key: str, value):
        self.profiles_data_raw[key] = value
        try:
            with open(self.config_path, "w") as f:
                json.dump(self.profiles_data_raw, f, indent=2)
        except Exception as e:
            print(f"Failed to update '{key}' preference: {e}", file=sys.stderr)

    def update_timer_display(self):
        self.timer_label.setText(
            f"Auto-launching in {self.time_left} second{'s' if self.time_left != 1 else ''}..."
        )
        self.update_launch_button_text()

    def update_launch_button_text(self):
        if hasattr(self, 'timer') and self.timer.isActive():
            self.launch_btn.setText(f"Launch Selected ({self.time_left}s)")
        else:
            self.launch_btn.setText("Launch Selected")

    def resolve_icon(self, icon_spec: str) -> QIcon:
        path = Path(icon_spec).expanduser()
        if path.is_absolute() and path.exists():
            return QIcon(str(path))

        return QIcon.fromTheme(icon_spec, QIcon.fromTheme("exec"))

    def cancel_and_close(self):
        self.stop_timer()
        self.close()

    def launch_profile(self):
        self.stop_timer()
        current_item = self.list_widget.currentItem()
        if not current_item:
            self.close()
            return

        profile = current_item.data(Qt.UserRole)
        commands = profile.get("commands", [])

        for cmd in commands:
            try:
                subprocess.Popen(
                    cmd,
                    shell=True,
                    start_new_session=True
                )
            except Exception as e:
                print(f"Failed to execute '{cmd}': {e}", file=sys.stderr)

        self.close()


def load_config():
    if not CONFIG_PATH.exists():
        local_config = Path(__file__).parent / "profiles.json"
        if local_config.exists():
            return local_config, local_config
    return CONFIG_PATH, CONFIG_PATH


def main():
    import os
    os.environ["QT_QPA_PLATFORM"] = "wayland;xcb"

    app = QApplication(sys.argv)

    app.setApplicationName("AutoMagik")
    app.setDesktopFileName("automagik")

    if ICON_PATH.exists():
        app.setWindowIcon(QIcon(str(ICON_PATH)))
    elif FALLBACK_ICON_PATH.exists():
        app.setWindowIcon(QIcon(str(FALLBACK_ICON_PATH)))
    else:
        local_icon = Path(__file__).parent / "Automagikbig.png"
        if local_icon.exists():
            app.setWindowIcon(QIcon(str(local_icon)))

    config_file, actual_path = load_config()
    if not config_file.exists():
        QMessageBox.critical(
            None,
            "AutoMagik Error",
            f"Configuration file not found at:\n{config_file}"
        )
        sys.exit(1)

    try:
        with open(config_file, "r") as f:
            data = json.load(f)
    except Exception as e:
        QMessageBox.critical(
            None,
            "AutoMagik Error",
            f"Failed to parse profiles JSON:\n{e}"
        )
        sys.exit(1)

    window = AutoMagikWindow(data, actual_path)
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
