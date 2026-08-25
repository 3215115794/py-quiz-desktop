from __future__ import annotations

from dataclasses import dataclass


SHORTCUT_SETTING_PREFIX = "shortcut_"


@dataclass(frozen=True)
class ShortcutAction:
    action_id: str
    label: str
    scope: str
    default: str

    @property
    def setting_key(self) -> str:
        return f"{SHORTCUT_SETTING_PREFIX}{self.action_id}"


SHORTCUT_ACTIONS: tuple[ShortcutAction, ...] = (
    ShortcutAction("previous_question", "上一题", "刷题 / 考试", "Left"),
    ShortcutAction("next_question", "下一题", "刷题 / 考试", "Right"),
    ShortcutAction("submit_answer", "提交答案 / 交卷", "刷题 / 考试", "Ctrl+Return"),
    ShortcutAction("toggle_star", "标记 / 取消重点", "刷题", "S"),
    ShortcutAction("answer_card", "打开答题卡", "刷题", "T"),
    ShortcutAction("select_answer_1", "选择第 1 个选项", "刷题 / 考试", "A"),
    ShortcutAction("select_answer_2", "选择第 2 个选项", "刷题 / 考试", "B"),
    ShortcutAction("select_answer_3", "选择第 3 个选项", "刷题 / 考试", "C"),
    ShortcutAction("select_answer_4", "选择第 4 个选项", "刷题 / 考试", "D"),
    ShortcutAction("select_answer_5", "选择第 5 个选项", "刷题 / 考试", "E"),
    ShortcutAction("select_answer_6", "选择第 6 个选项", "刷题 / 考试", "F"),
)


SHORTCUT_DEFAULTS = {
    action.setting_key: action.default
    for action in SHORTCUT_ACTIONS
}


SELECT_ANSWER_ACTIONS = {
    f"select_answer_{index}": index - 1
    for index in range(1, 7)
}
