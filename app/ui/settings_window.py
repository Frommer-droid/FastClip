from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QCloseEvent, QGuiApplication
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from app.version import __version__


class SettingsWindow(QWidget):
    closed = Signal()
    autostart_changed = Signal(bool)
    elevated_autostart_changed = Signal(bool)
    relaunch_as_admin_requested = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("settingsRoot")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setAutoFillBackground(True)
        self.setWindowTitle(f"FastClip v{__version__} - Настройки")
        self.setWindowFlags(Qt.WindowType.Window)
        self.resize(760, 460)

        self._tab_widget = QTabWidget()
        self._tab_widget.setDocumentMode(True)
        self._tab_widget.setTabPosition(QTabWidget.TabPosition.North)
        self._tab_widget.setTabShape(QTabWidget.TabShape.Rounded)

        self._autostart_checkbox = QCheckBox("Запускать при старте Windows")
        self._autostart_checkbox.toggled.connect(self.autostart_changed.emit)

        self._elevated_autostart_checkbox = QCheckBox(
            "Запускать с правами администратора (Планировщик задач)"
        )
        self._elevated_autostart_checkbox.setEnabled(False)
        self._elevated_autostart_checkbox.toggled.connect(
            self.elevated_autostart_changed.emit
        )

        system_page = QWidget()
        system_layout = QVBoxLayout(system_page)
        system_layout.setContentsMargins(14, 14, 14, 14)
        system_layout.setSpacing(10)
        system_layout.addWidget(self._autostart_checkbox)

        elevated_row = QHBoxLayout()
        elevated_row.setContentsMargins(26, 0, 0, 0)
        elevated_row.addWidget(self._elevated_autostart_checkbox)
        elevated_row.addStretch(1)
        system_layout.addLayout(elevated_row)

        autostart_hint = QLabel(
            "В обычном режиме создаётся ярлык FastClip в папке автозагрузки Windows. "
            "В режиме администратора создаётся задача Планировщика задач Windows с "
            "наивысшими правами (без окна UAC при входе), чтобы хоткей и автовставка "
            "работали и в окнах администратора."
        )
        autostart_hint.setObjectName("settingsHint")
        autostart_hint.setWordWrap(True)
        system_layout.addWidget(autostart_hint)

        separator = QFrame()
        separator.setObjectName("settingsSeparator")
        separator.setFrameShape(QFrame.Shape.HLine)
        separator.setFixedHeight(1)
        system_layout.addWidget(separator)

        self._privilege_status_label = QLabel()
        self._privilege_status_label.setObjectName("privilegeStatus")
        self._privilege_status_label.setWordWrap(True)
        system_layout.addWidget(self._privilege_status_label)

        relaunch_row = QHBoxLayout()
        relaunch_row.setContentsMargins(0, 2, 0, 0)
        self._relaunch_admin_button = QPushButton("Перезапустить от имени администратора")
        self._relaunch_admin_button.setObjectName("primaryButton")
        self._relaunch_admin_button.clicked.connect(
            self.relaunch_as_admin_requested.emit
        )
        relaunch_row.addWidget(self._relaunch_admin_button)
        relaunch_row.addStretch(1)
        system_layout.addLayout(relaunch_row)

        system_layout.addStretch(1)

        self._tab_widget.addTab(system_page, "System")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)
        layout.addWidget(self._tab_widget)

        self._settings_stylesheet = self._build_settings_stylesheet()
        self.setStyleSheet(self._settings_stylesheet)
        self.set_running_as_admin(False)

    def set_autostart_enabled(self, enabled: bool) -> None:
        self.set_autostart_state(
            enabled=enabled,
            elevated=self._elevated_autostart_checkbox.isChecked() if enabled else False,
        )

    def set_autostart_state(self, *, enabled: bool, elevated: bool) -> None:
        blocked_main = self._autostart_checkbox.blockSignals(True)
        blocked_elevated = self._elevated_autostart_checkbox.blockSignals(True)
        try:
            self._autostart_checkbox.setChecked(bool(enabled))
            self._elevated_autostart_checkbox.setEnabled(bool(enabled))
            self._elevated_autostart_checkbox.setChecked(bool(enabled and elevated))
        finally:
            self._autostart_checkbox.blockSignals(blocked_main)
            self._elevated_autostart_checkbox.blockSignals(blocked_elevated)

    def set_running_as_admin(self, is_admin: bool) -> None:
        if is_admin:
            self._privilege_status_label.setText(
                "Текущий запуск: с правами администратора — хоткей и автовставка "
                "работают во всех окнах, включая запущенные от имени администратора."
            )
            self._privilege_status_label.setProperty("elevated", "true")
        else:
            self._privilege_status_label.setText(
                "Текущий запуск: обычные права — в окнах, запущенных от имени "
                "администратора, хоткей и автовставка заблокированы Windows (UIPI)."
            )
            self._privilege_status_label.setProperty("elevated", "false")
        self._privilege_status_label.style().unpolish(self._privilege_status_label)
        self._privilege_status_label.style().polish(self._privilege_status_label)
        self._relaunch_admin_button.setVisible(not is_admin)

    def show_window(self, center: bool) -> None:
        if center:
            screen = QGuiApplication.primaryScreen()
            if screen is not None:
                rect = screen.availableGeometry()
                x = rect.x() + (rect.width() - self.width()) // 2
                y = rect.y() + (rect.height() - self.height()) // 2
                self.move(x, y)

        self.setStyleSheet(self._settings_stylesheet)
        self.style().polish(self)
        self.show()
        self.raise_()
        self.activateWindow()

    def show_error(self, message: str) -> None:
        msg_box = QMessageBox(self)
        msg_box.setWindowTitle("FastClip")
        msg_box.setIcon(QMessageBox.Icon.Warning)
        msg_box.setText(message)
        msg_box.setStandardButtons(QMessageBox.StandardButton.Ok)
        msg_box.setStyleSheet(self._build_message_box_stylesheet())
        msg_box.exec()

    def closeEvent(self, event: QCloseEvent) -> None:
        self.closed.emit()
        event.accept()

    @staticmethod
    def _build_settings_stylesheet() -> str:
        return """
            QWidget#settingsRoot {
                background: #282C34;
                color: #ABB2BF;
                border: 1px solid #3E4451;
                border-radius: 12px;
            }
            QWidget#settingsRoot QTabWidget::pane {
                border: 1px solid #3E4451;
                border-radius: 8px;
                top: -1px;
                background: #21252B;
            }
            QWidget#settingsRoot QTabBar::tab {
                background: #252C38;
                color: #ABB2BF;
                border: 1px solid #3B414D;
                border-top-left-radius: 8px;
                border-top-right-radius: 8px;
                padding: 7px 14px;
                margin-right: 4px;
                min-width: 90px;
            }
            QWidget#settingsRoot QTabBar::tab:selected {
                background: #1E3A5F;
                color: #3AE2CE;
                border: 1px solid #2A4B75;
            }
            QWidget#settingsRoot QTabBar::tab:!selected {
                margin-top: 2px;
            }
            QWidget#settingsRoot QCheckBox {
                color: #ABB2BF;
                spacing: 10px;
                font-size: 15px;
            }
            QWidget#settingsRoot QCheckBox:disabled {
                color: #636D83;
            }
            QWidget#settingsRoot QCheckBox::indicator {
                width: 18px;
                height: 18px;
                border: 1px solid #3B414D;
                border-radius: 5px;
                background: #1F2530;
            }
            QWidget#settingsRoot QCheckBox::indicator:checked {
                border: 1px solid #2A4B75;
                background: #3E5F8A;
            }
            QWidget#settingsRoot QCheckBox::indicator:disabled {
                border: 1px solid #2E3440;
                background: #1B2028;
            }
            QWidget#settingsRoot QLabel#settingsHint {
                color: #93A0B8;
            }
            QWidget#settingsRoot QFrame#settingsSeparator {
                background: #3E4451;
                border: none;
            }
            QWidget#settingsRoot QLabel#privilegeStatus[elevated="true"] {
                color: #98C379;
            }
            QWidget#settingsRoot QLabel#privilegeStatus[elevated="false"] {
                color: #E5C07B;
            }
            QWidget#settingsRoot QPushButton#primaryButton {
                background: #3E5F8A;
                color: #FFFFFF;
                border: 1px solid #2F4D73;
                border-radius: 8px;
                padding: 7px 14px;
                font-weight: 600;
            }
            QWidget#settingsRoot QPushButton#primaryButton:hover {
                background: #4A74A8;
            }
            QWidget#settingsRoot QPushButton#primaryButton:pressed {
                background: #2F4D73;
            }
        """

    @staticmethod
    def _build_message_box_stylesheet() -> str:
        return """
            QMessageBox {
                background: #282C34;
                color: #ABB2BF;
            }
            QMessageBox QLabel {
                color: #ABB2BF;
            }
            QMessageBox QPushButton {
                background: #3E5F8A;
                color: #FFFFFF;
                border: 1px solid #2F4D73;
                border-radius: 8px;
                padding: 6px 12px;
                min-width: 90px;
                font-weight: 700;
            }
            QMessageBox QPushButton:hover {
                background: #4A74A8;
            }
            QMessageBox QPushButton:pressed {
                background: #2F4D73;
            }
        """
