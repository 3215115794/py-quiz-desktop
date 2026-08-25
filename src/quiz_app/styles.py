from __future__ import annotations

from pathlib import Path


def build_stylesheet(
    font_size: int = 14,
    question_font_size: int = 18,
    ui_scale: int = 100,
) -> str:
    ui_scale = max(80, min(120, int(ui_scale)))
    scale = ui_scale / 100
    font_size = max(12, min(22, int(font_size)))
    question_font_size = max(16, min(30, int(question_font_size)))
    font_size = max(10, round(font_size * scale))
    question_font_size = max(13, round(question_font_size * scale))
    button_padding_v = max(6, round(10 * scale))
    button_padding_h = max(10, round(16 * scale))
    input_padding_v = max(6, round(9 * scale))
    input_padding_h = max(8, round(12 * scale))
    answer_card_size = max(30, round(38 * scale))
    number_step_size = max(30, round(36 * scale))
    number_edit_width = max(70, round(86 * scale))
    number_input_width = number_step_size * 2 + number_edit_width + round(20 * scale)
    number_input_height = max(36, round(42 * scale))
    practice_feedback_height = max(48, round(56 * scale))
    check_icon = (Path(__file__).resolve().parent / "assets" / "check.svg").as_posix()
    combo_arrow = (Path(__file__).resolve().parent / "assets" / "icons" / "chevron-down.svg").as_posix()
    return f"""
    QWidget {{
        background: transparent;
        color: #172033;
        font-family: "Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI", sans-serif;
        font-size: {font_size}px;
        outline: 0;
    }}

    QMainWindow, QWidget#AppShell, QStackedWidget#PageStack {{
        background: #f7f9fc;
    }}

    QWidget#PracticePage,
    QWidget#PracticePageContent,
    QScrollArea#PracticePageScrollArea {{
        background: #ffffff;
        border: 0;
    }}

    QLabel {{
        background: transparent;
    }}

    QLabel#PageTitle {{
        font-size: {font_size + 10}px;
        font-weight: 700;
        color: #111827;
        padding: 1px 0 4px 0;
    }}

    QLabel#Subtitle {{
        color: #667085;
        padding: 2px 0;
    }}

    QLabel#QuestionStem {{
        color: #111827;
        font-size: {question_font_size}px;
        font-weight: 500;
        line-height: 160%;
    }}

    QFrame#Panel, QFrame#StatCard, QFrame#HomeCard, QFrame#SettingsSection, QFrame#SettingsMenu, QFrame#StartPanel,
    QFrame#SummaryStrip, QFrame#DirectoryStatusBar, QFrame#DirectoryPanel, QFrame#HomePrimaryPanel,
    QFrame#PracticeSetupBar, QFrame#PracticeActionBar, QFrame#ExamConfigPanel, QFrame#ExamActionBar, QFrame#ListToolbar,
    QFrame#WrongRoundPanel, QFrame#WrongDetailPanel, QFrame#SettingsActionBar {{
        background: #ffffff;
        border: 1px solid #dde4ec;
        border-radius: 12px;
    }}

    QFrame#MiniStatCard {{
        background: #f8fafc;
        border: 0;
        border-radius: 8px;
    }}

    QFrame#ActionStrip {{
        background: #f8fafc;
        border: 1px solid #e1e7f0;
        border-radius: 10px;
    }}

    QFrame#QuestionContent {{
        background: transparent;
        border: 0;
    }}

    QFrame#QuestionContent[context="practice"] {{
        background: #ffffff;
    }}

    QFrame#PracticeQuestionPanel {{
        background: #ffffff;
        border: 0;
        border-radius: 0;
    }}

    QFrame#HomeCard:hover {{
        border-color: #8bb7ff;
        background: #fbfdff;
    }}

    QLabel#HomeCardTitle {{
        color: #101828;
        font-size: {font_size + 4}px;
        font-weight: 700;
    }}

    QLabel#HomeCardSubtitle {{
        color: #5f6b7a;
        line-height: 150%;
    }}

    QLabel#StatValue {{
        color: #101828;
        font-size: {font_size + 10}px;
        font-weight: 800;
    }}

    QLabel#StatTitle {{
        color: #667085;
        font-weight: 600;
    }}

    QLabel#StatValueSmall {{
        color: #101828;
        font-size: {font_size + 5}px;
        font-weight: 800;
    }}

    QLabel#SectionTitle {{
        color: #111827;
        font-size: {font_size + 2}px;
        font-weight: 800;
    }}

    QLabel#QuestionSessionTitle {{
        color: #111827;
        font-size: {font_size + 6}px;
        font-weight: 800;
    }}

    QLabel#ControlGroupTitle {{
        color: #344054;
        font-weight: 800;
        padding: 2px 0;
    }}

    QFrame#PracticeActionBar {{
        background: #ffffff;
        border: 0;
        border-top: 1px solid #dce3eb;
        border-radius: 0;
        margin: 0;
    }}

    QFrame#PracticeFeedbackSlot {{
        min-height: {practice_feedback_height}px;
        max-height: {practice_feedback_height}px;
        background: #ffffff;
        border: 1px solid transparent;
        border-radius: 10px;
        margin: 0 28px 8px 28px;
    }}

    QFrame#PracticeFeedbackSlot[outcome="idle"] {{
        background: #ffffff;
        border-color: transparent;
        border-radius: 0;
        margin: 0 0 8px 0;
    }}

    QFrame#PracticeFeedbackSlot[outcome="correct"] {{
        background: #ecfdf3;
        border-color: #86efac;
    }}

    QFrame#PracticeFeedbackSlot[outcome="wrong"] {{
        background: #fff1f2;
        border-color: #fca5a5;
    }}

    QFrame#ExamActionBar {{
        border-radius: 12px;
        margin: 0 28px 8px 28px;
    }}

    QFrame#DirectoryStatusBar {{
        min-height: 48px;
    }}

    QSplitter#WrongBookWorkspace::handle {{
        background: transparent;
        width: 10px;
    }}

    QPushButton {{
        background: #ffffff;
        border: 1px solid #d0d7e2;
        border-radius: 8px;
        padding: {button_padding_v}px {button_padding_h}px;
        color: #1f2937;
        outline: 0;
        min-height: 20px;
    }}

    QPushButton:hover {{
        border-color: #0f8a72;
        color: #0f766e;
    }}

    QPushButton:focus {{
        border: 2px solid #2e90fa;
    }}

    QPushButton#PrimaryButton {{
        background: #0f8a72;
        border-color: #0f8a72;
        color: #ffffff;
        font-weight: 700;
    }}

    QPushButton#PrimaryButton:hover {{
        background: #0b745f;
        border-color: #0b745f;
        color: #ffffff;
    }}

    QPushButton#SecondaryButton {{
        background: #ffffff;
        border-color: #d0d7e2;
        color: #344054;
        font-weight: 600;
    }}

    QPushButton#SecondaryAccentButton {{
        background: #ffffff;
        border-color: #7cc7b8;
        color: #0f766e;
        font-weight: 700;
    }}

    QPushButton#SecondaryAccentButton:hover {{
        background: #f0fdfa;
        border-color: #0f8a72;
        color: #0f766e;
    }}

    QPushButton#HighlightedImportButton {{
        background: #ffffff;
        border-color: #84adff;
        color: #175cd3;
        font-weight: 700;
    }}

    QPushButton#HighlightedImportButton:hover {{
        background: #eff6ff;
        border-color: #2563eb;
        color: #175cd3;
    }}

    QPushButton#DangerButton {{
        background: #fff5f5;
        border-color: #ffc9c9;
        color: #b42318;
    }}

    QPushButton#SettingsMenuButton {{
        text-align: left;
        border: 0;
        background: transparent;
        padding: 10px 12px;
        font-weight: 600;
    }}

    QPushButton#SettingsMenuButton:hover {{
        background: #eef4ff;
        color: #1d4ed8;
    }}

    QPushButton#SettingsMenuButton:checked {{
        background: #dbeafe;
        color: #1d4ed8;
    }}

    QPushButton#SegmentedButton {{
        background: #ffffff;
        border: 1px solid #cfd8e6;
        border-radius: 8px;
        padding: 7px 14px;
        min-height: 22px;
        color: #475467;
    }}

    QPushButton#SegmentedButton:checked {{
        background: #eaf8f4;
        border-color: #0f8a72;
        color: #08715f;
        font-weight: 700;
    }}

    QPushButton#AnswerCardButton {{
        min-width: {answer_card_size}px;
        max-width: {answer_card_size}px;
        min-height: {answer_card_size}px;
        max-height: {answer_card_size}px;
        padding: 4px;
        border-radius: 10px;
        background: #f3f6fa;
        border: 1px solid #d7e0ec;
        color: #667085;
        font-weight: 700;
    }}

    QPushButton#AnswerCardButton[state="current"] {{
        background: #2563eb;
        border-color: #2563eb;
        color: #ffffff;
    }}

    QPushButton#AnswerCardButton[state="answered"] {{
        background: #dcfce7;
        border-color: #86efac;
        color: #166534;
    }}

    QPushButton#AnswerCardButton[state="correct"] {{
        background: #dcfce7;
        border-color: #86efac;
        color: #166534;
    }}

    QPushButton#AnswerCardButton[state="wrong"] {{
        background: #fee2e2;
        border-color: #fca5a5;
        color: #991b1b;
    }}

    QPushButton#AnswerCardButton[state="current_correct"] {{
        background: #22c55e;
        border-color: #16a34a;
        color: #ffffff;
    }}

    QPushButton#AnswerCardButton[state="current_wrong"] {{
        background: #ef4444;
        border-color: #dc2626;
        color: #ffffff;
    }}

    QPushButton#AnswerCardButton[state="starred"] {{
        background: #ffedd5;
        border-color: #fb923c;
        color: #9a3412;
    }}

    QPushButton#AnswerCardButton[state="current_starred"] {{
        background: #f97316;
        border-color: #ea580c;
        color: #ffffff;
    }}

    QPushButton#AnswerCardButton[state="starred_correct"] {{
        background: #dcfce7;
        border-color: #fb923c;
        color: #166534;
    }}

    QPushButton#AnswerCardButton[state="starred_wrong"] {{
        background: #fee2e2;
        border-color: #fb923c;
        color: #991b1b;
    }}

    QLineEdit, QComboBox, QSpinBox, QKeySequenceEdit {{
        background: #ffffff;
        border: 1px solid #cfd8e6;
        border-radius: 9px;
        padding: {input_padding_v}px {input_padding_h}px;
        min-height: 26px;
        selection-background-color: #dbeafe;
        selection-color: #111827;
        outline: 0;
    }}

    QWidget#NumberInput {{
        background: transparent;
        min-width: {number_input_width}px;
        max-width: {number_input_width}px;
        min-height: {number_input_height}px;
        max-height: {number_input_height}px;
    }}

    QLineEdit#NumberInputEdit {{
        min-width: {number_edit_width}px;
        max-width: {number_edit_width}px;
        min-height: {number_step_size}px;
        max-height: {number_step_size}px;
        padding: 0;
        font-weight: 700;
    }}

    QPushButton#NumberStepButton {{
        min-width: {number_step_size}px;
        max-width: {number_step_size}px;
        min-height: {number_step_size}px;
        max-height: {number_step_size}px;
        padding: 0;
        border-radius: 9px;
        background: #eef4ff;
        border-color: #c7d7fe;
        color: #1d4ed8;
        font-size: {font_size + 4}px;
        font-weight: 800;
    }}

    QPushButton#NumberStepButton:hover {{
        background: #dbeafe;
        border-color: #60a5fa;
    }}

    QWidget#CountField {{
        background: #f8fafc;
        border: 1px solid #e1e7f0;
        border-radius: 10px;
        min-width: 220px;
    }}

    QSpinBox::up-button,
    QSpinBox::down-button,
    QSpinBox::up-arrow,
    QSpinBox::down-arrow {{
        width: 0;
        height: 0;
        border: 0;
        image: none;
    }}

    QComboBox {{
        padding-right: 34px;
    }}

    QComboBox::drop-down {{
        width: 32px;
        border: 0;
        border-left: 1px solid #e2e8f0;
        border-top-right-radius: 9px;
        border-bottom-right-radius: 9px;
        background: #f8fafc;
    }}

    QComboBox::down-arrow {{
        image: url("{combo_arrow}");
        width: 13px;
        height: 13px;
    }}

    QComboBox QAbstractItemView {{
        background: #ffffff;
        border: 1px solid #cfd8e6;
        border-radius: 8px;
        padding: 6px;
        outline: 0;
        selection-background-color: #e8f1ff;
        selection-color: #111827;
    }}

    QComboBox QAbstractItemView::item {{
        min-height: 30px;
        padding: 7px 10px;
        border-radius: 6px;
    }}

    QComboBox QAbstractItemView::item:hover {{
        background: #f1f5fb;
    }}

    QComboBox QAbstractItemView::item:selected {{
        background: #e8f1ff;
        color: #111827;
        border: 0;
    }}

    QTreeWidget, QListWidget, QListView, QTextEdit, QTableWidget, QTableView {{
        background: #ffffff;
        border: 1px solid #dce3ef;
        border-radius: 10px;
        padding: 6px;
        selection-background-color: #dbeafe;
        selection-color: #111827;
        outline: 0;
    }}

    QDialog {{
        background: #f4f6fb;
    }}

    QScrollArea {{
        background: #ffffff;
        border: 1px solid #dce3ef;
        border-radius: 10px;
    }}

    QScrollArea#PageScrollArea {{
        background: #f4f6fb;
        border: 0;
        border-radius: 0;
    }}

    QScrollArea QWidget {{
        background: transparent;
    }}

    QWidget#PageContent {{
        background: #f4f6fb;
    }}

    QWidget#SettingsSubPage {{
        background: transparent;
    }}

    QSplitter::handle {{
        background: #dbe3ef;
        border-radius: 3px;
    }}

    QSplitter::handle:horizontal {{
        width: 8px;
    }}

    QSplitter::handle:hover {{
        background: #9fb3d1;
    }}

    QTreeWidget::branch, QTreeView::branch {{
        background: transparent;
        border: 0;
        image: none;
    }}

    QTreeWidget::branch:has-children:closed,
    QTreeWidget::branch:closed:has-children,
    QTreeWidget::branch:open:has-children,
    QTreeView::branch:has-children:closed,
    QTreeView::branch:closed:has-children,
    QTreeView::branch:open:has-children {{
        image: none;
        border: 0;
    }}

    QTreeWidget::item, QTableWidget::item, QTableView::item {{
        padding: 8px;
    }}

    QTreeWidget::item:selected, QTableWidget::item:selected, QTableView::item:selected {{
        background: #e8f1ff;
        color: #111827;
        border: 0;
    }}

    QTreeWidget#CategoryCheckTree {{
        min-height: 96px;
    }}

    QTableView#DataTable {{
        alternate-background-color: #fbfcfd;
        padding: 0;
    }}

    QTableView#DataTable::item:hover {{
        background: #f1f7f5;
    }}

    QListView#AnswerCardList {{
        background: #ffffff;
        border: 1px solid #e1e7ef;
        border-radius: 8px;
        padding: 8px;
        outline: 0;
    }}

    QLabel#EmptyState {{
        color: #667085;
        background: #ffffff;
        border: 1px dashed #cfd8e6;
        border-radius: 10px;
        padding: 24px;
    }}

    QTreeWidget#CategoryCheckTree::indicator {{
        width: 20px;
        height: 20px;
    }}

    QTreeWidget#CategoryCheckTree::indicator:unchecked {{
        border: 2px solid #8a98ad;
        border-radius: 5px;
        background: #ffffff;
    }}

    QTreeWidget#CategoryCheckTree::indicator:checked {{
        border: 2px solid #2563eb;
        border-radius: 5px;
        background: #2563eb;
        image: url("{check_icon}");
    }}

    QFrame#AnswerCardPanel {{
        background: #ffffff;
        border: 1px solid #d9e2ef;
        border-radius: 10px;
    }}

    QLabel#AnswerCardTitle {{
        color: #111827;
        font-weight: 800;
        padding-bottom: 8px;
    }}

    QTabWidget#AnswerCardTabs::pane {{
        background: #ffffff;
        border: 1px solid #d9e2ef;
        border-radius: 10px;
        top: -1px;
    }}

    QTabWidget#AnswerCardTabs QTabBar::tab {{
        background: #edf2f7;
        border: 1px solid #d9e2ef;
        border-bottom: 0;
        border-top-left-radius: 8px;
        border-top-right-radius: 8px;
        color: #667085;
        font-weight: 700;
        padding: 9px 14px;
        margin-right: 5px;
    }}

    QTabWidget#AnswerCardTabs QTabBar::tab:selected {{
        background: #ffffff;
        color: #0f766e;
        border-color: #b7d8d0;
    }}

    QTabWidget#AnswerCardTabs QTabBar::tab:hover:!selected {{
        background: #e6eef7;
        color: #1d4ed8;
    }}

    QWidget#AnswerCardTypePage, QWidget#AnswerCardGrid {{
        background: #ffffff;
    }}

    QScrollArea#AnswerCardScroll {{
        background: #ffffff;
        border: 0;
        border-radius: 10px;
    }}

    QLabel#AnswerCardStats {{
        background: #f0f9f6;
        border: 1px solid #cce8df;
        border-radius: 8px;
        color: #176b5b;
        font-weight: 700;
        padding: 10px 12px;
    }}

    QFrame#AnswerOption {{
        background: #ffffff;
        border: 1px solid #e1e7f0;
        border-radius: 10px;
        min-height: 72px;
        outline: 0;
    }}

    QFrame#AnswerOption:hover {{
        border-color: #2563eb;
        background: #f8fbff;
    }}

    QFrame#AnswerOption[state="selected"] {{
        background: #eff6ff;
        border-color: #93c5fd;
    }}

    QFrame#AnswerOption[state="correct"] {{
        background: #f0fdf4;
        border-color: #86efac;
    }}

    QFrame#AnswerOption[state="wrong"] {{
        background: #fff1f2;
        border-color: #fca5a5;
    }}

    QLabel#AnswerText {{
        background: transparent;
        color: #808895;
        font-size: {question_font_size}px;
        font-weight: 500;
    }}

    QLabel#AnswerText[state="correct"] {{
        color: #166534;
    }}

    QLabel#AnswerText[state="wrong"] {{
        color: #991b1b;
    }}

    QLabel#AnswerBadge {{
        background: #f3f6fa;
        color: #8b95a1;
        border-radius: 10px;
        font-size: {font_size + 6}px;
        font-weight: 800;
        qproperty-alignment: AlignCenter;
    }}

    QLabel#AnswerBadge[state="selected"] {{
        background: #60a5fa;
        color: #ffffff;
    }}

    QLabel#AnswerBadge[state="correct"] {{
        background: #6fcf97;
        color: #ffffff;
    }}

    QLabel#AnswerBadge[state="wrong"] {{
        background: #ef7d86;
        color: #ffffff;
    }}

    QLabel#ImageOptionDisplay {{
        background: #ffffff;
        border: 1px solid #d7e0ec;
        border-radius: 8px;
        padding: 10px;
        color: #667085;
    }}

    QLabel#ImageOptionDisplay[presentation="practice"] {{
        background: #fbfcfe;
        border: 1px solid #d7e0ec;
        border-radius: 8px;
        padding: 10px;
    }}

    QWidget#ImageOptionStage {{
        background: #ffffff;
    }}

    QWidget#ImageAnswerButtonGrid {{
        background: #ffffff;
    }}

    QPushButton#ImagePreviewButton {{
        background: transparent;
        border: 0;
        color: #526174;
        padding: 5px 10px;
        min-height: 20px;
    }}

    QPushButton#ImagePreviewButton:hover {{
        background: #f1f5f9;
        color: #0f766e;
    }}

    QWidget#ImageAnswerButtonRow {{
        background: transparent;
    }}

    QFrame#ImageAnswerButton {{
        background: #ffffff;
        border: 2px solid #111827;
        border-radius: 4px;
        min-height: 62px;
        outline: 0;
    }}

    QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QKeySequenceEdit:focus,
    QTextEdit:focus, QTreeWidget:focus, QListView:focus, QTableWidget:focus, QTableView:focus {{
        border: 2px solid #2e90fa;
    }}

    QFrame#ComboPopup {{
        background: #ffffff;
        border: 1px solid #cfd8e6;
        border-radius: 10px;
        padding: 0;
    }}

    QListView#ComboPopupView,
    QListView#ComboPopupView:focus {{
        background: #ffffff;
        border: 0;
        border-radius: 9px;
        padding: 6px;
        outline: 0;
        selection-background-color: #e8f1ff;
        selection-color: #111827;
    }}

    QListView#ComboPopupView::item {{
        min-height: 32px;
        padding: 6px 10px;
        border: 0;
        border-radius: 6px;
    }}

    QListView#ComboPopupView::item:hover {{
        background: #f1f5fb;
    }}

    QListView#ComboPopupView::item:selected {{
        background: #e8f1ff;
        color: #111827;
        border: 0;
    }}

    QFrame#ImageAnswerButton:hover {{
        border-color: #2563eb;
        background: #f8fbff;
    }}

    QFrame#ImageAnswerButton[state="selected"] {{
        background: #eff6ff;
        border-color: #2563eb;
    }}

    QFrame#ImageAnswerButton[state="correct"] {{
        background: #ecfdf3;
        border-color: #16a34a;
    }}

    QFrame#ImageAnswerButton[state="wrong"] {{
        background: #fff1f2;
        border-color: #dc2626;
    }}

    QFrame#ImageAnswerButton[appearance="practice"] {{
        background: #ffffff;
        border: 1px solid #d7e0ec;
        border-radius: 10px;
        min-height: 58px;
    }}

    QFrame#ImageAnswerButton[appearance="practice"]:hover {{
        background: #f8fbff;
        border-color: #2563eb;
    }}

    QFrame#ImageAnswerButton[appearance="practice"][state="selected"] {{
        background: #eff6ff;
        border-color: #2563eb;
    }}

    QFrame#ImageAnswerButton[appearance="practice"][state="correct"] {{
        background: #ecfdf3;
        border-color: #16a34a;
    }}

    QFrame#ImageAnswerButton[appearance="practice"][state="wrong"] {{
        background: #fff1f2;
        border-color: #dc2626;
    }}

    QLabel#ImageAnswerText {{
        color: #111827;
        font-size: {font_size + 12}px;
        font-weight: 800;
    }}

    QLabel#ImageAnswerText[state="correct"] {{
        color: #166534;
    }}

    QLabel#ImageAnswerText[state="wrong"] {{
        color: #991b1b;
    }}

    QLabel#AnswerResult {{
        border-radius: 10px;
        padding: 18px 20px;
        font-size: {font_size + 2}px;
        font-weight: 700;
    }}

    QLabel#AnswerResult[outcome="correct"] {{
        background: #ecfdf3;
        border: 1px solid #86efac;
        color: #14532d;
    }}

    QLabel#AnswerResult[outcome="wrong"] {{
        background: #fff1f2;
        border: 1px solid #fca5a5;
        color: #7f1d1d;
    }}

    QLabel#AnswerResult[context="practice"] {{
        background: transparent;
        border: 0;
        border-radius: 0;
        padding: 0;
        font-size: {font_size + 1}px;
        font-weight: 700;
        color: transparent;
    }}

    QLabel#AnswerResult[context="practice"][outcome="correct"] {{
        background: transparent;
        border: 0;
        color: #14532d;
    }}

    QLabel#AnswerResult[context="practice"][outcome="wrong"] {{
        background: transparent;
        border: 0;
        color: #7f1d1d;
    }}

    QDialog#ImagePreviewDialog {{
        background: #f7f9fc;
    }}

    QScrollArea#ImagePreviewScroll {{
        background: #ffffff;
        border: 1px solid #d7e0ec;
        border-radius: 8px;
    }}

    QLabel#ImagePreviewDisplay {{
        background: #ffffff;
        color: #667085;
    }}

    QCheckBox {{
        spacing: 10px;
        padding: 4px 0;
        background: transparent;
        color: #1f2937;
        min-height: 24px;
        outline: 0;
    }}

    QCheckBox:focus {{
        color: #175cd3;
    }}

    QCheckBox::indicator {{
        width: 22px;
        height: 22px;
    }}

    QCheckBox::indicator:unchecked {{
        border: 2px solid #8a98ad;
        border-radius: 5px;
        background: #ffffff;
    }}

    QCheckBox::indicator:checked {{
        border: 2px solid #2563eb;
        border-radius: 5px;
        background: #2563eb;
        image: url("{check_icon}");
    }}

    QHeaderView::section {{
        background: #eef2f7;
        border: 0;
        border-bottom: 1px solid #dce3ef;
        padding: 8px;
        font-weight: 600;
    }}

    QScrollBar:vertical {{
        background: transparent;
        width: 10px;
        margin: 8px 2px 8px 2px;
    }}

    QScrollBar::handle:vertical {{
        background: #cbd5e1;
        border-radius: 5px;
        min-height: 36px;
    }}

    QScrollBar::handle:vertical:hover {{
        background: #94a3b8;
    }}

    QScrollBar::add-line:vertical,
    QScrollBar::sub-line:vertical,
    QScrollBar::add-page:vertical,
    QScrollBar::sub-page:vertical {{
        background: transparent;
        border: 0;
        height: 0;
    }}

    QScrollBar::up-arrow:vertical,
    QScrollBar::down-arrow:vertical {{
        image: none;
        width: 0;
        height: 0;
    }}

    QScrollBar:horizontal {{
        background: transparent;
        height: 10px;
        margin: 2px 8px 2px 8px;
    }}

    QScrollBar::handle:horizontal {{
        background: #cbd5e1;
        border-radius: 5px;
        min-width: 36px;
    }}

    QScrollBar::handle:horizontal:hover {{
        background: #94a3b8;
    }}

    QScrollBar::add-line:horizontal,
    QScrollBar::sub-line:horizontal,
    QScrollBar::add-page:horizontal,
    QScrollBar::sub-page:horizontal {{
        background: transparent;
        border: 0;
        width: 0;
    }}

    QScrollBar::left-arrow:horizontal,
    QScrollBar::right-arrow:horizontal {{
        image: none;
        width: 0;
        height: 0;
    }}

    QFrame#TopNavigation {{
        background: #ffffff;
        border: 0;
        border-bottom: 1px solid #e4e7ec;
        border-radius: 0;
    }}

    QPushButton#BrandButton {{
        background: transparent;
        border: 0;
        color: #101828;
        font-size: {font_size + 3}px;
        font-weight: 800;
        padding: 8px 10px;
        text-align: left;
    }}

    QPushButton#BrandButton:hover,
    QPushButton#BrandButton[active="true"] {{
        background: #f2f4f7;
        color: #0f766e;
    }}

    QPushButton#NavigationButton {{
        background: transparent;
        border: 0;
        border-bottom: 3px solid transparent;
        border-radius: 0;
        color: #344054;
        font-weight: 600;
        padding: 11px 12px 9px 12px;
    }}

    QPushButton#NavigationButton:hover {{
        background: #f8fafc;
        color: #0f766e;
        border-bottom-color: #b7dfd6;
    }}

    QPushButton#NavigationButton:checked {{
        background: #ffffff;
        color: #0f766e;
        border-bottom-color: #0f8a72;
    }}

    QToolButton#NavigationMoreButton,
    QToolButton#MoreButton {{
        background: #ffffff;
        border: 1px solid #d0d7e2;
        border-radius: 8px;
        color: #344054;
        font-weight: 600;
        padding: {button_padding_v}px {button_padding_h}px;
    }}

    QToolButton#NavigationMoreButton:hover,
    QToolButton#MoreButton:hover,
    QToolButton#NavigationMoreButton[active="true"] {{
        background: #f0fdfa;
        border-color: #7cc7b8;
        color: #0f766e;
    }}

    QMenu {{
        background: #ffffff;
        border: 1px solid #dce3eb;
        border-radius: 8px;
        padding: 6px;
    }}

    QMenu::item {{
        border-radius: 6px;
        padding: 9px 28px 9px 10px;
        color: #344054;
    }}

    QMenu::item:selected {{
        background: #ecfdf8;
        color: #0f766e;
    }}

    QMenu::separator {{
        background: #eaecf0;
        height: 1px;
        margin: 5px 8px;
    }}

    QWidget#HeaderZoomControl {{
        background: transparent;
    }}

    QFrame#InlineStat {{
        background: transparent;
        border: 0;
    }}

    QFrame#VerticalDivider {{
        background: #e4e7ec;
        border: 0;
        min-width: 1px;
        max-width: 1px;
    }}

    QLabel#SummaryTitle {{
        color: #101828;
        font-size: {font_size + 1}px;
        font-weight: 800;
        padding-right: 8px;
    }}

    QLabel#SummaryText {{
        color: #667085;
        padding: 3px 0;
    }}

    QFrame#HomeLibraryRow {{
        background: #fbfcfd;
        border: 1px solid #e4e7ec;
        border-radius: 10px;
    }}

    QLabel#FooterHint {{
        color: #667085;
        padding: 8px 4px;
    }}

    QTreeWidget#CategoryTree {{
        background: #ffffff;
        border: 1px solid #e1e7ef;
        border-radius: 8px;
        padding: 0;
        alternate-background-color: #fbfcfd;
    }}

    QTreeWidget#CategoryTree::item {{
        min-height: 40px;
        padding: 9px 10px;
        border-bottom: 1px solid #eef1f5;
    }}

    QTreeWidget#CategoryTree::item:hover {{
        background: #f6faf9;
    }}

    QTreeWidget#CategoryTree::item:selected {{
        background: #eaf8f4;
        color: #101828;
    }}
    """
