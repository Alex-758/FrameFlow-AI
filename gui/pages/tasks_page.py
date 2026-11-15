"""任务记录页：真实读取 tasks.json（阶段 1 通常为空，如实显示空态）。"""
from __future__ import annotations

from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.task_queue import TaskHistoryStore


class TasksPage(QWidget):
    def __init__(self, app_context, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._store = TaskHistoryStore()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)

        actions = QHBoxLayout()
        refresh_btn = QPushButton(self.tr("刷新"))
        clear_btn = QPushButton(self.tr("清空记录"))
        clear_btn.setObjectName("danger")
        refresh_btn.clicked.connect(self.refresh)
        clear_btn.clicked.connect(self._clear)
        actions.addWidget(refresh_btn)
        actions.addWidget(clear_btn)
        actions.addStretch(1)
        layout.addLayout(actions)

        self.table = QTableWidget()
        self.table.setColumnCount(6)
        self.table.setHorizontalHeaderLabels([
            self.tr("任务 ID"), self.tr("名称"), self.tr("状态"),
            self.tr("创建时间"), self.tr("完成时间"), self.tr("输出文件"),
        ])
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        layout.addWidget(self.table, 1)

        self.empty_label = QLabel(self.tr("暂无任务记录。视频处理功能将在阶段 3 上线，届时每个任务都会记录在此。"))
        self.empty_label.setObjectName("sectionHint")
        self.empty_label.setWordWrap(True)
        layout.addWidget(self.empty_label)

        self.refresh()

    def refresh(self) -> None:
        records = self._store.list_all()
        self.table.setRowCount(len(records))
        for row, record in enumerate(records):
            values = [
                record.task_id, record.name, record.status,
                record.created_at, record.finished_at or "—",
                record.output_file or "—",
            ]
            for column, value in enumerate(values):
                self.table.setItem(row, column, QTableWidgetItem(str(value)))
        self.empty_label.setVisible(not records)

    def _clear(self) -> None:
        result = QMessageBox.question(
            self, self.tr("清空记录"),
            self.tr("确定清空全部任务记录吗？该操作不可撤销。"),
        )
        if result == QMessageBox.StandardButton.Yes:
            self._store.clear()
            self.refresh()
