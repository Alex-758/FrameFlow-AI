"""模型管理页：注册表 × 磁盘真实状态 + SHA256 深度校验（阶段 5）。

扫描（快）核对存在性与大小；深度校验（慢，逐文件哈希）按需手动触发。
引擎未注册的一律如实标注，绝不伪造可用状态。
"""
from __future__ import annotations

from PySide6.QtCore import QUrl, Qt
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from models.model_manager import ModelManager
from utils.file_utils import ensure_dir, human_size


class ModelsPage(QWidget):
    def __init__(self, app_context, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ctx = app_context
        self._manager: ModelManager = app_context.core.model_manager

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)

        # 模型目录设置行
        dir_row = QHBoxLayout()
        dir_label = QLabel(self.tr("模型目录："))
        self.dir_edit = QLabel(str(self._ctx.models_dir))
        self.dir_edit.setObjectName("muted")
        choose_btn = QPushButton(self.tr("更改目录…"))
        open_btn = QPushButton(self.tr("打开目录"))
        refresh_btn = QPushButton(self.tr("刷新扫描"))
        verify_btn = QPushButton(self.tr("SHA256 深度校验"))
        verify_btn.setToolTip(self.tr("逐文件与注册表哈希比对（约几百 MB，需数秒）"))
        choose_btn.clicked.connect(self._choose_dir)
        open_btn.clicked.connect(self._open_dir)
        refresh_btn.clicked.connect(self.refresh)
        verify_btn.clicked.connect(self._deep_verify)
        dir_row.addWidget(dir_label)
        dir_row.addWidget(self.dir_edit, 1)
        dir_row.addWidget(choose_btn)
        dir_row.addWidget(open_btn)
        dir_row.addWidget(refresh_btn)
        dir_row.addWidget(verify_btn)
        layout.addLayout(dir_row)

        # 模型列表
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels([
            self.tr("模型"), self.tr("类型"), self.tr("版本"),
            self.tr("大小"), self.tr("许可证"), self.tr("引擎"), self.tr("状态"),
        ])
        self.tree.setRootIsDecorated(False)
        self.tree.setAlternatingRowColors(True)
        self.tree.setUniformRowHeights(True)
        layout.addWidget(self.tree, 1)

        self.hint_label = QLabel()
        self.hint_label.setObjectName("sectionHint")
        self.hint_label.setWordWrap(True)
        layout.addWidget(self.hint_label)

        self.refresh()

    # ---- 数据 ----
    def refresh(self) -> None:
        model_dir = self._ctx.models_dir
        self.dir_edit.setText(str(model_dir))
        statuses = self._manager.scan(model_dir)

        self.tree.clear()
        for status in statuses:
            item = QTreeWidgetItem([
                status.name,
                status.display_type,
                status.version,
                human_size(status.total_expected_size),
                status.license,
                status.engine_text,
                status.status_text,
            ])
            item.setData(0, Qt.ItemDataRole.UserRole, status.id)
            self.tree.addTopLevelItem(item)
        for column in range(self.tree.columnCount()):
            self.tree.resizeColumnToContents(column)
            if self.tree.columnWidth(column) > 220:
                self.tree.setColumnWidth(column, 220)

        if any(s.status_text == "未下载（文件缺失）" for s in statuses):
            hint = self.tr(
                "部分模型文件不在当前模型目录中。你已下载的模型位于 D:\\Video Models——"
                "可点击“更改目录”指向它；模型下载器（多源+断点续传）在阶段 5 后续实现。"
            )
        else:
            hint = self.tr(
                "“SHA256 深度校验”可逐文件核对模型完整性（与注册表哈希基准比对）；"
                "AI 引擎实现后将在此页与处理页自动解锁，不会伪造可用状态。"
            )
        self.hint_label.setText(hint)

    # ---- 动作 ----
    def _deep_verify(self) -> None:
        """逐文件 SHA256 校验（同步执行；总量几百 MB，数秒内完成）。"""
        report = self._manager.deep_verify(self._ctx.models_dir)
        ready_lines = [f"{s.name}：{verdict}" for s, verdict in report if s.files_ready == len(s.files) and s.files]
        broken_lines = [
            f"{s.name}：{verdict}" for s, verdict in report
            if "不一致" in verdict or "缺失" in verdict
        ]
        lines = ready_lines + ["", *broken_lines] if broken_lines else ready_lines
        QMessageBox.information(
            self, self.tr("SHA256 深度校验结果"), "\n".join(lines) or self.tr("无可校验文件")
        )

    def _choose_dir(self) -> None:
        chosen = QFileDialog.getExistingDirectory(
            self, self.tr("选择模型目录"), str(self._ctx.models_dir)
        )
        if chosen:
            self._ctx.settings.set("models.directory", chosen)
            self.refresh()

    def _open_dir(self) -> None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(ensure_dir(self._ctx.models_dir))))
