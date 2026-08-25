from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Generic, Iterable, Sequence, TypeVar

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QItemSelectionModel, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QAbstractItemView, QHeaderView, QTableView


RowT = TypeVar("RowT")


@dataclass(frozen=True)
class TableColumnSpec(Generic[RowT]):
    header: str
    value: Callable[[RowT], object]
    width: int | None = None
    stretch: bool = False
    alignment: Qt.AlignmentFlag = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
    foreground: Callable[[RowT], str | QColor | None] | None = None
    tooltip: Callable[[RowT], str | None] | None = None


class ReadOnlyTableModel(QAbstractTableModel, Generic[RowT]):
    """以不可变行序列驱动的轻量只读表格模型。"""

    def __init__(
        self,
        columns: Sequence[TableColumnSpec[RowT]],
        *,
        row_id: Callable[[RowT], object],
        rows: Sequence[RowT] = (),
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.columns = tuple(columns)
        self._row_id = row_id
        self._rows = tuple(rows)
        self._display_rows: tuple[tuple[str, ...], ...] = ()
        self._row_ids: tuple[object, ...] = ()
        self._foreground_rows: tuple[tuple[QColor | None, ...], ...] = ()
        self._rebuild_cache()

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._rows)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.columns)

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not 0 <= index.row() < len(self._rows):
            return None
        return self._data_for(index.row(), index.column(), role)

    def multiData(self, index: QModelIndex, role_data_span) -> None:
        if not index.isValid() or not 0 <= index.row() < len(self._rows):
            for role_data in role_data_span:
                role_data.clearData()
            return
        row = index.row()
        column = index.column()
        for role_data in role_data_span:
            value = self._data_for(row, column, role_data.role())
            if value is None:
                role_data.clearData()
            else:
                role_data.setData(value)

    def _data_for(self, row_index: int, column_index: int, role: int):
        row = self._rows[row_index]
        column = self.columns[column_index]
        if role == Qt.ItemDataRole.DisplayRole:
            return self._display_rows[row_index][column_index]
        if role == Qt.ItemDataRole.UserRole:
            return self._row_ids[row_index]
        if role == Qt.ItemDataRole.TextAlignmentRole:
            return column.alignment
        if role == Qt.ItemDataRole.ForegroundRole and column.foreground is not None:
            return self._foreground_rows[row_index][column_index]
        if role == Qt.ItemDataRole.ToolTipRole:
            if column.tooltip is not None:
                return column.tooltip(row)
            value = column.value(row)
            return str(value) if value not in (None, "") else None
        return None

    def headerData(
        self,
        section: int,
        orientation: Qt.Orientation,
        role: int = Qt.ItemDataRole.DisplayRole,
    ):
        if (
            role == Qt.ItemDataRole.DisplayRole
            and orientation == Qt.Orientation.Horizontal
            and 0 <= section < len(self.columns)
        ):
            return self.columns[section].header
        return None

    def replace_rows(self, rows: Sequence[RowT]) -> None:
        self.beginResetModel()
        self._rows = tuple(rows)
        self._rebuild_cache()
        self.endResetModel()

    def _rebuild_cache(self) -> None:
        self._row_ids = tuple(self._row_id(row) for row in self._rows)
        self._display_rows = tuple(
            tuple(
                "" if (value := column.value(row)) is None else str(value)
                for column in self.columns
            )
            for row in self._rows
        )
        self._foreground_rows = tuple(
            tuple(
                (
                    QColor(color)
                    if isinstance((color := column.foreground(row)), str)
                    else color
                )
                if column.foreground is not None
                else None
                for column in self.columns
            )
            for row in self._rows
        )

    def rows(self) -> tuple[RowT, ...]:
        return self._rows

    def row_at(self, row: int) -> RowT | None:
        return self._rows[row] if 0 <= row < len(self._rows) else None

    def row_id_at(self, row: int):
        return self._row_ids[row] if 0 <= row < len(self._row_ids) else None

    def index_for_row_id(self, row_id: object) -> QModelIndex:
        for row, current_id in enumerate(self._row_ids):
            if current_id == row_id:
                return self.index(row, 0)
        return QModelIndex()


class CheckableTableModel(ReadOnlyTableModel[RowT]):
    def __init__(
        self,
        columns: Sequence[TableColumnSpec[RowT]],
        *,
        row_id: Callable[[RowT], object],
        check_column: int = 0,
        checked_ids: Iterable[object] = (),
        rows: Sequence[RowT] = (),
        parent=None,
    ) -> None:
        super().__init__(columns, row_id=row_id, rows=rows, parent=parent)
        self.check_column = check_column
        self._checked_ids = set(checked_ids)

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        if role == Qt.ItemDataRole.CheckStateRole and index.column() == self.check_column:
            row_id = self.row_id_at(index.row())
            return (
                Qt.CheckState.Checked
                if row_id in self._checked_ids
                else Qt.CheckState.Unchecked
            )
        return super().data(index, role)

    def flags(self, index: QModelIndex) -> Qt.ItemFlag:
        flags = super().flags(index)
        if index.isValid() and index.column() == self.check_column:
            flags |= Qt.ItemFlag.ItemIsUserCheckable
        return flags

    def setData(self, index: QModelIndex, value, role: int = Qt.ItemDataRole.EditRole) -> bool:
        if role != Qt.ItemDataRole.CheckStateRole or index.column() != self.check_column:
            return False
        row_id = self.row_id_at(index.row())
        if row_id is None:
            return False
        if value == Qt.CheckState.Checked.value or value == Qt.CheckState.Checked:
            self._checked_ids.add(row_id)
        else:
            self._checked_ids.discard(row_id)
        self.dataChanged.emit(index, index, [Qt.ItemDataRole.CheckStateRole])
        return True

    def checked_ids(self) -> tuple[object, ...]:
        return tuple(
            row_id
            for row in range(self.rowCount())
            if (row_id := self.row_id_at(row)) in self._checked_ids
        )

    def set_all_checked(self, checked: bool) -> None:
        if checked:
            self._checked_ids = {
                self.row_id_at(row)
                for row in range(self.rowCount())
                if self.row_id_at(row) is not None
            }
        else:
            self._checked_ids.clear()
        if self.rowCount():
            self.dataChanged.emit(
                self.index(0, self.check_column),
                self.index(self.rowCount() - 1, self.check_column),
                [Qt.ItemDataRole.CheckStateRole],
            )


class SmoothTableView(QTableView, Generic[RowT]):
    """统一表格交互和滚动策略，避免逐页重复配置。"""

    def __init__(
        self,
        model: ReadOnlyTableModel[RowT],
        *,
        selection_mode: QAbstractItemView.SelectionMode = QAbstractItemView.SelectionMode.ExtendedSelection,
        row_height: int = 54,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("DataTable")
        self.setModel(model)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(selection_mode)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setWordWrap(False)
        self.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.setAlternatingRowColors(True)
        self.setShowGrid(False)
        self.verticalHeader().hide()
        self.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        self.verticalHeader().setDefaultSectionSize(row_height)
        self.horizontalHeader().setMinimumSectionSize(56)
        self.horizontalHeader().setDefaultAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        )
        self._configure_columns(model.columns)

    @property
    def table_model(self) -> ReadOnlyTableModel[RowT]:
        model = self.model()
        assert isinstance(model, ReadOnlyTableModel)
        return model

    def _configure_columns(self, columns: Sequence[TableColumnSpec[RowT]]) -> None:
        header = self.horizontalHeader()
        for index, column in enumerate(columns):
            if column.stretch:
                header.setSectionResizeMode(index, QHeaderView.ResizeMode.Stretch)
            else:
                header.setSectionResizeMode(index, QHeaderView.ResizeMode.Interactive)
                if column.width is not None:
                    header.resizeSection(index, column.width)

    def set_rows(
        self,
        rows: Sequence[RowT],
        *,
        preserve_selection: bool = False,
        preserve_scroll: bool = True,
    ) -> None:
        selected_ids = self.selected_row_ids() if preserve_selection else ()
        scroll_value = self.verticalScrollBar().value() if preserve_scroll else 0
        self.table_model.replace_rows(rows)
        if selected_ids:
            selection_model = self.selectionModel()
            for row_id in selected_ids:
                index = self.table_model.index_for_row_id(row_id)
                if index.isValid():
                    selection_model.select(
                        index,
                        QItemSelectionModel.SelectionFlag.Select
                        | QItemSelectionModel.SelectionFlag.Rows,
                    )
        if preserve_scroll:
            self.verticalScrollBar().setValue(scroll_value)

    def selected_row_ids(self) -> tuple[object, ...]:
        selection_model = self.selectionModel()
        if selection_model is None:
            return ()
        return tuple(
            self.table_model.row_id_at(index.row())
            for index in selection_model.selectedRows()
            if self.table_model.row_id_at(index.row()) is not None
        )

    def current_row_id(self):
        index = self._active_row_index()
        return self.table_model.row_id_at(index.row()) if index.isValid() else None

    def current_row(self) -> RowT | None:
        index = self._active_row_index()
        return self.table_model.row_at(index.row()) if index.isValid() else None

    def _active_row_index(self) -> QModelIndex:
        index = self.currentIndex()
        if index.isValid():
            return index
        selection_model = self.selectionModel()
        selected = selection_model.selectedRows() if selection_model is not None else []
        return selected[0] if selected else QModelIndex()
