from __future__ import annotations

import sqlite3
import sys
import hashlib
import json
import shutil
import uuid
from contextlib import contextmanager
from datetime import datetime
from os import environ
from pathlib import Path
from typing import Iterable, Iterator, Sequence

from .models import (
    Category,
    ImportedQuestion,
    Option,
    PracticeRound,
    QUESTION_TYPE_ORDER,
    Question,
    QuestionImage,
    QuestionListRow,
    RoundWrongQuestion,
    WrongQuestionListRow,
    WrongRound,
)
from .numeric_stem_repair import NumericStemRepairMatch, repair_stem
from .shortcuts import SHORTCUT_DEFAULTS


_FILTER_UNSET = object()


def default_db_path() -> Path:
    override = environ.get("PYQUIZ_DB_PATH", "").strip()
    if override:
        return Path(override).expanduser().resolve()
    if getattr(sys, "frozen", False):
        base = Path(environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
        return base / "PyQuizDesktop" / "quiz_app.db"
    return Path(__file__).resolve().parents[2] / "data" / "quiz_app.db"


class QuizDatabase:
    def __init__(self, path: str | Path | None = None) -> None:
        self._memory_connection: sqlite3.Connection | None = None
        self._temporary_storage_root: Path | None = None
        if path == ":memory:":
            self.path: Path | str = ":memory:"
            self._memory_connection = self._open_connection(":memory:")
            temp_parent = Path.cwd() / "build" / "tmp_media"
            temp_parent.mkdir(parents=True, exist_ok=True)
            self._temporary_storage_root = temp_parent / f"pyquiz_media_{uuid.uuid4().hex}"
            self._temporary_storage_root.mkdir(parents=True, exist_ok=True)
            self._storage_root = self._temporary_storage_root
        else:
            self.path = Path(path) if path is not None else default_db_path()
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self._storage_root = self.path.parent
        self.media_root = self._storage_root / "media" / "question_images"

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = self._memory_connection or self._open_connection(self.path)
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            if self._memory_connection is None:
                conn.close()

    def close(self) -> None:
        if self._memory_connection is not None:
            self._memory_connection.close()
            self._memory_connection = None
        if self._temporary_storage_root is not None:
            shutil.rmtree(self._temporary_storage_root, ignore_errors=True)
            self._temporary_storage_root = None

    def resolve_media_path(self, image_path: str) -> Path:
        path = Path(image_path)
        if path.is_absolute():
            return path
        return self._storage_root / path

    def _open_connection(self, path: str | Path) -> sqlite3.Connection:
        conn = sqlite3.connect(path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def initialize(self) -> None:
        with self.connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS categories (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    parent_id INTEGER REFERENCES categories(id) ON DELETE CASCADE,
                    source_file TEXT,
                    description TEXT NOT NULL DEFAULT '',
                    notes TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS questions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    category_id INTEGER NOT NULL REFERENCES categories(id) ON DELETE CASCADE,
                    type TEXT NOT NULL CHECK(type IN ('single', 'multiple', 'true_false', 'fill_blank')),
                    stem TEXT NOT NULL,
                    answer_text TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS options (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    question_id INTEGER NOT NULL REFERENCES questions(id) ON DELETE CASCADE,
                    label TEXT NOT NULL,
                    content TEXT NOT NULL,
                    sort_order INTEGER NOT NULL
                );

                CREATE TABLE IF NOT EXISTS question_images (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    question_id INTEGER NOT NULL REFERENCES questions(id) ON DELETE CASCADE,
                    image_path TEXT NOT NULL,
                    sort_order INTEGER NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS question_state (
                    question_id INTEGER PRIMARY KEY REFERENCES questions(id) ON DELETE CASCADE,
                    is_starred INTEGER NOT NULL DEFAULT 0,
                    wrong_count INTEGER NOT NULL DEFAULT 0,
                    correct_count INTEGER NOT NULL DEFAULT 0,
                    last_answer TEXT,
                    last_correct INTEGER,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS attempts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    question_id INTEGER NOT NULL REFERENCES questions(id) ON DELETE CASCADE,
                    round_id INTEGER REFERENCES wrong_rounds(id) ON DELETE SET NULL,
                    practice_round_id INTEGER REFERENCES practice_rounds(id) ON DELETE SET NULL,
                    mode TEXT NOT NULL,
                    selected_answer TEXT NOT NULL,
                    is_correct INTEGER NOT NULL,
                    exam_id TEXT,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS wrong_rounds (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    category_id INTEGER REFERENCES categories(id) ON DELETE SET NULL,
                    source TEXT NOT NULL,
                    round_number INTEGER NOT NULL,
                    total_count INTEGER NOT NULL DEFAULT 0,
                    wrong_count INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS wrong_round_items (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    round_id INTEGER NOT NULL REFERENCES wrong_rounds(id) ON DELETE CASCADE,
                    question_id INTEGER NOT NULL REFERENCES questions(id) ON DELETE CASCADE,
                    selected_answer TEXT NOT NULL,
                    correct_answer TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    UNIQUE(round_id, question_id)
                );

                CREATE TABLE IF NOT EXISTS practice_rounds (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    category_id INTEGER REFERENCES categories(id) ON DELETE SET NULL,
                    source TEXT NOT NULL CHECK(source IN ('practice', 'wrong')),
                    wrong_round_id INTEGER REFERENCES wrong_rounds(id) ON DELETE SET NULL,
                    source_wrong_round_id INTEGER REFERENCES wrong_rounds(id) ON DELETE SET NULL,
                    parent_round_id INTEGER REFERENCES practice_rounds(id) ON DELETE SET NULL,
                    round_kind TEXT NOT NULL DEFAULT 'practice',
                    round_number INTEGER NOT NULL,
                    title TEXT NOT NULL,
                    total_count INTEGER NOT NULL DEFAULT 0,
                    current_index INTEGER NOT NULL DEFAULT 0,
                    status TEXT NOT NULL DEFAULT 'in_progress',
                    visible_in_wrongbook INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    completed_at TEXT
                );

                CREATE TABLE IF NOT EXISTS practice_round_questions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    practice_round_id INTEGER NOT NULL REFERENCES practice_rounds(id) ON DELETE CASCADE,
                    question_id INTEGER NOT NULL REFERENCES questions(id) ON DELETE CASCADE,
                    sort_order INTEGER NOT NULL,
                    selected_answer TEXT NOT NULL DEFAULT '',
                    is_submitted INTEGER NOT NULL DEFAULT 0,
                    is_correct INTEGER,
                    ever_wrong INTEGER NOT NULL DEFAULT 0,
                    wrong_attempt_count INTEGER NOT NULL DEFAULT 0,
                    first_wrong_answer TEXT NOT NULL DEFAULT '',
                    last_wrong_answer TEXT NOT NULL DEFAULT '',
                    corrected_at TEXT,
                    updated_at TEXT NOT NULL,
                    UNIQUE(practice_round_id, question_id),
                    UNIQUE(practice_round_id, sort_order)
                );

                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_questions_category ON questions(category_id);
                CREATE INDEX IF NOT EXISTS idx_options_question ON options(question_id);
                CREATE INDEX IF NOT EXISTS idx_question_images_question ON question_images(question_id);
                CREATE INDEX IF NOT EXISTS idx_attempts_question ON attempts(question_id);
                CREATE INDEX IF NOT EXISTS idx_wrong_rounds_category ON wrong_rounds(category_id);
                CREATE INDEX IF NOT EXISTS idx_wrong_round_items_round ON wrong_round_items(round_id);
                CREATE INDEX IF NOT EXISTS idx_practice_rounds_category ON practice_rounds(category_id);
                CREATE INDEX IF NOT EXISTS idx_practice_rounds_source_wrong ON practice_rounds(source_wrong_round_id);
                CREATE INDEX IF NOT EXISTS idx_practice_round_questions_round ON practice_round_questions(practice_round_id);
                CREATE INDEX IF NOT EXISTS idx_practice_round_questions_question ON practice_round_questions(question_id);
                """
            )
            self._migrate_schema(conn)
            now = _now()
            defaults = {
                "default_exam_single_count": "10",
                "default_exam_multiple_count": "5",
                "default_exam_true_false_count": "5",
                "default_exam_fill_blank_count": "5",
                "default_shuffle_questions": "1",
                "default_shuffle_options": "0",
                "font_size": "14",
                "question_font_size": "18",
                "ui_scale": "100",
                "auto_submit_after_choice": "0",
                "practice_auto_next_after_answer": "0",
                "remember_practice_progress": "1",
                "remember_exam_progress": "1",
                "default_allow_unanswered_submit": "0",
                "default_show_exam_detail": "1",
                "default_exam_auto_next": "0",
                "confirm_delete_wrong_round": "1",
            }
            defaults.update(SHORTCUT_DEFAULTS)
            for key, value in defaults.items():
                conn.execute(
                    """
                    INSERT OR IGNORE INTO settings(key, value, updated_at)
                    VALUES (?, ?, ?)
                    """,
                    (key, value, now),
                )
            self._migrate_legacy_practice_session_state(conn)

    def import_questions(self, questions: Sequence[ImportedQuestion]) -> int:
        if not questions:
            return 0
        with self.connect() as conn:
            count = 0
            for question in questions:
                category_id = self._get_or_create_category(
                    conn,
                    question.category_path,
                    question.source_path.name if hasattr(question, "source_path") else None,
                )
                now = _now()
                cursor = conn.execute(
                    """
                    INSERT INTO questions(category_id, type, stem, answer_text, created_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        category_id,
                        question.question_type,
                        question.stem,
                        question.answer_text,
                        now,
                    ),
                )
                question_id = int(cursor.lastrowid)
                for sort_order, option in enumerate(question.options, start=1):
                    conn.execute(
                        """
                        INSERT INTO options(question_id, label, content, sort_order)
                        VALUES (?, ?, ?, ?)
                        """,
                        (question_id, option.label, option.content, sort_order),
                    )
                for sort_order, image in enumerate(question.option_images, start=1):
                    self._save_question_image(conn, question_id, image, sort_order, now)
                conn.execute(
                    """
                    INSERT INTO question_state(question_id, updated_at)
                    VALUES (?, ?)
                    """,
                    (question_id, now),
                )
                count += 1
            return count

    def list_categories(self) -> list[Category]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT c.*,
                       (SELECT COUNT(*) FROM questions q WHERE q.category_id = c.id) AS question_count
                FROM categories c
                ORDER BY COALESCE(c.parent_id, 0), c.id
                """
            ).fetchall()
            id_to_path: dict[int, str] = {}
            categories: list[Category] = []
            for row in rows:
                parent_id = row["parent_id"]
                path = row["name"]
                if parent_id is not None and parent_id in id_to_path:
                    path = f"{id_to_path[parent_id]} / {row['name']}"
                id_to_path[row["id"]] = path
                categories.append(
                    Category(
                        id=row["id"],
                        name=row["name"],
                        parent_id=parent_id,
                        path=path,
                        question_count=row["question_count"],
                        description=row["description"] or "",
                        notes=row["notes"] or "",
                        source_file=row["source_file"] or "",
                    )
                )
            return categories

    def create_category(
        self,
        name: str,
        *,
        parent_id: int | None = None,
        description: str = "",
        notes: str = "",
    ) -> int:
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("目录名称不能为空")
        with self.connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO categories(name, parent_id, source_file, description, notes, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (clean_name, parent_id, None, description.strip(), notes.strip(), _now()),
            )
            return int(cursor.lastrowid)

    def update_category(
        self,
        category_id: int,
        *,
        name: str,
        description: str = "",
        notes: str = "",
    ) -> None:
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("目录名称不能为空")
        with self.connect() as conn:
            conn.execute(
                """
                UPDATE categories
                SET name = ?, description = ?, notes = ?
                WHERE id = ?
                """,
                (clean_name, description.strip(), notes.strip(), category_id),
            )

    def delete_category(self, category_id: int) -> None:
        with self.connect() as conn:
            category = conn.execute(
                "SELECT id FROM categories WHERE id = ?",
                (category_id,),
            ).fetchone()
            if category is None:
                raise ValueError("要删除的题库不存在")
            category_ids = self._descendant_category_ids(conn, category_id)
            if category_ids:
                placeholders = ",".join("?" for _ in category_ids)
                image_paths = [
                    str(row["image_path"])
                    for row in conn.execute(
                        f"""
                        SELECT i.image_path
                        FROM question_images i
                        JOIN questions q ON q.id = i.question_id
                        WHERE q.category_id IN ({placeholders})
                        """,
                        tuple(category_ids),
                    ).fetchall()
                ]
                conn.execute(
                    f"DELETE FROM wrong_rounds WHERE category_id IN ({placeholders})",
                    tuple(category_ids),
                )
                conn.execute(
                    f"DELETE FROM practice_rounds WHERE category_id IN ({placeholders})",
                    tuple(category_ids),
                )
            else:
                image_paths = []
            conn.execute("DELETE FROM categories WHERE id = ?", (category_id,))
            conn.execute(
                """
                DELETE FROM practice_rounds
                WHERE NOT EXISTS (
                    SELECT 1
                    FROM practice_round_questions
                    WHERE practice_round_questions.practice_round_id = practice_rounds.id
                )
                """
            )
            self._remove_unreferenced_media_files(conn, image_paths)
            self._refresh_wrong_round_counts(conn)
            conn.execute("DELETE FROM wrong_rounds WHERE wrong_count = 0")

    def duplicate_category(self, category_id: int, *, name: str | None = None) -> int:
        with self.connect() as conn:
            source = conn.execute(
                "SELECT * FROM categories WHERE id = ?",
                (category_id,),
            ).fetchone()
            if source is None:
                raise ValueError("要复制的目录不存在")
            root_name = (name or self._copy_name(conn, source["parent_id"], source["name"])).strip()
            if not root_name:
                raise ValueError("目录名称不能为空")
            return self._copy_category_tree(conn, int(category_id), source["parent_id"], root_name)

    def create_category_from_questions(
        self,
        parent_id: int,
        *,
        name: str,
        question_ids: Sequence[int],
        description: str = "",
        notes: str = "",
    ) -> int:
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("目录名称不能为空")
        if not question_ids:
            raise ValueError("没有可编入子题库的题目")
        with self.connect() as conn:
            parent = conn.execute(
                "SELECT id FROM categories WHERE id = ?",
                (parent_id,),
            ).fetchone()
            if parent is None:
                raise ValueError("请选择有效的父题库")
            category_name = self._unique_category_name(conn, parent_id, clean_name)
            cursor = conn.execute(
                """
                INSERT INTO categories(name, parent_id, source_file, description, notes, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (category_name, parent_id, None, description.strip(), notes.strip(), _now()),
            )
            new_category_id = int(cursor.lastrowid)
            self._copy_questions_by_id(conn, question_ids, new_category_id, starred=True)
            return new_category_id

    def get_questions(
        self,
        category_id: int | None = None,
        *,
        category_ids: Sequence[int] | None = None,
        only_wrong: bool = False,
        only_starred: bool = False,
        question_ids: Sequence[int] | None = None,
        limit: int | None = None,
        shuffle: bool = False,
    ) -> list[Question]:
        with self.connect() as conn:
            clauses: list[str] = []
            params: list[object] = []
            if category_ids is not None:
                if not category_ids:
                    return []
                ids = []
                seen_ids: set[int] = set()
                for selected_category_id in category_ids:
                    for descendant_id in self._descendant_category_ids(conn, int(selected_category_id)):
                        if descendant_id not in seen_ids:
                            seen_ids.add(descendant_id)
                            ids.append(descendant_id)
                if not ids:
                    return []
                placeholders = ",".join("?" for _ in ids)
                clauses.append(f"q.category_id IN ({placeholders})")
                params.extend(ids)
            elif category_id is not None:
                ids = self._descendant_category_ids(conn, category_id)
                if not ids:
                    return []
                placeholders = ",".join("?" for _ in ids)
                clauses.append(f"q.category_id IN ({placeholders})")
                params.extend(ids)
            if only_wrong:
                clauses.append("s.wrong_count > 0")
            if only_starred:
                clauses.append("s.is_starred = 1")
            if question_ids is not None:
                if not question_ids:
                    return []
                placeholders = ",".join("?" for _ in question_ids)
                clauses.append(f"q.id IN ({placeholders})")
                params.extend(question_ids)
            where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
            order_by = "ORDER BY RANDOM()" if shuffle else "ORDER BY q.id"
            limit_sql = "LIMIT ?" if limit is not None else ""
            if limit is not None:
                params.append(limit)
            rows = conn.execute(
                f"""
                SELECT q.*,
                       COALESCE(s.is_starred, 0) AS is_starred,
                       COALESCE(s.wrong_count, 0) AS wrong_count,
                       (
                           SELECT COUNT(*) FROM practice_round_questions history
                           WHERE history.question_id = q.id AND history.ever_wrong = 1
                       ) AS wrong_round_count,
                       COALESCE(s.correct_count, 0) AS correct_count,
                       s.last_correct AS last_correct
                FROM questions q
                LEFT JOIN question_state s ON s.question_id = q.id
                {where}
                {order_by}
                {limit_sql}
                """,
                params,
            ).fetchall()
            return [self._row_to_question(conn, row) for row in rows]

    def list_question_rows(
        self,
        category_id: int | None = None,
        *,
        only_starred: bool = False,
    ) -> list[QuestionListRow]:
        """返回列表页所需字段，不装配题目选项和图片。"""
        with self.connect() as conn:
            clauses: list[str] = []
            params: list[object] = []
            if category_id is not None:
                category_ids = self._descendant_category_ids(conn, category_id)
                if not category_ids:
                    return []
                placeholders = ",".join("?" for _ in category_ids)
                clauses.append(f"q.category_id IN ({placeholders})")
                params.extend(category_ids)
            if only_starred:
                clauses.append("COALESCE(s.is_starred, 0) = 1")
            where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
            rows = conn.execute(
                f"""
                SELECT q.id,
                       q.category_id,
                       q.type,
                       q.stem,
                       COALESCE(s.is_starred, 0) AS is_starred,
                       COALESCE(history.wrong_round_count, 0) AS wrong_round_count,
                       s.last_correct AS last_correct
                FROM questions q
                LEFT JOIN question_state s ON s.question_id = q.id
                LEFT JOIN (
                    SELECT question_id, COUNT(*) AS wrong_round_count
                    FROM practice_round_questions
                    WHERE ever_wrong = 1
                    GROUP BY question_id
                ) history ON history.question_id = q.id
                {where}
                ORDER BY q.id
                """,
                params,
            ).fetchall()
            return [
                QuestionListRow(
                    id=int(row["id"]),
                    category_id=int(row["category_id"]),
                    question_type=str(row["type"]),
                    stem=str(row["stem"]),
                    is_starred=bool(row["is_starred"]),
                    wrong_round_count=int(row["wrong_round_count"]),
                    last_correct=(
                        bool(row["last_correct"])
                        if row["last_correct"] is not None
                        else None
                    ),
                )
                for row in rows
            ]

    def get_practice_question_ids(self, category_id: int) -> tuple[int, ...]:
        """按刷题顺序返回题库快照中的题目 ID。

        轮次匹配只需要题目 ID，独立查询可避免加载每道题及其文字、图片选项。
        """
        with self.connect() as conn:
            category_ids = self._descendant_category_ids(conn, category_id)
            if not category_ids:
                return ()
            placeholders = ",".join("?" for _ in category_ids)
            rows = conn.execute(
                f"""
                SELECT id
                FROM questions
                WHERE category_id IN ({placeholders})
                ORDER BY CASE type
                    WHEN 'single' THEN 0
                    WHEN 'multiple' THEN 1
                    WHEN 'true_false' THEN 2
                    WHEN 'fill_blank' THEN 3
                    ELSE 99
                END,
                id
                """,
                category_ids,
            ).fetchall()
            return tuple(int(row["id"]) for row in rows)

    def get_question(self, question_id: int) -> Question | None:
        questions = self.get_questions(question_ids=[question_id])
        return questions[0] if questions else None

    def count_questions_by_type(
        self,
        category_id: int | None = None,
        *,
        category_ids: Sequence[int] | None = None,
    ) -> dict[str, int]:
        counts = {question_type: 0 for question_type in QUESTION_TYPE_ORDER}
        with self.connect() as conn:
            clauses: list[str] = []
            params: list[object] = []
            if category_ids is not None:
                if not category_ids:
                    return counts
                ids = []
                seen_ids: set[int] = set()
                for selected_category_id in category_ids:
                    for descendant_id in self._descendant_category_ids(conn, int(selected_category_id)):
                        if descendant_id not in seen_ids:
                            seen_ids.add(descendant_id)
                            ids.append(descendant_id)
                if not ids:
                    return counts
                placeholders = ",".join("?" for _ in ids)
                clauses.append(f"category_id IN ({placeholders})")
                params.extend(ids)
            elif category_id is not None:
                ids = self._descendant_category_ids(conn, category_id)
                if not ids:
                    return counts
                placeholders = ",".join("?" for _ in ids)
                clauses.append(f"category_id IN ({placeholders})")
                params.extend(ids)
            where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
            rows = conn.execute(
                f"""
                SELECT type, COUNT(*) AS count
                FROM questions
                {where}
                GROUP BY type
                """,
                params,
            ).fetchall()
        for row in rows:
            question_type = row["type"]
            if question_type in counts:
                counts[question_type] = int(row["count"])
        return counts

    def preview_numeric_stem_repairs(self, limit: int | None = None) -> list[NumericStemRepairMatch]:
        with self.connect() as conn:
            return self._numeric_stem_repair_matches(conn, limit=limit)

    def repair_numeric_stems(self) -> int:
        with self.connect() as conn:
            matches = self._numeric_stem_repair_matches(conn)
            updated = 0
            for match in matches:
                cursor = conn.execute(
                    """
                    UPDATE questions
                    SET stem = ?
                    WHERE id = ? AND stem = ?
                    """,
                    (match.new_stem, match.question_id, match.old_stem),
                )
                updated += cursor.rowcount
            return updated

    def _numeric_stem_repair_matches(
        self,
        conn: sqlite3.Connection,
        *,
        limit: int | None = None,
    ) -> list[NumericStemRepairMatch]:
        rows = conn.execute("SELECT id, stem FROM questions ORDER BY id").fetchall()
        matches: list[NumericStemRepairMatch] = []
        for row in rows:
            fixed = repair_stem(str(row["stem"]))
            if fixed is None:
                continue
            matches.append(
                NumericStemRepairMatch(
                    question_id=int(row["id"]),
                    old_stem=str(row["stem"]),
                    new_stem=fixed,
                )
            )
            if limit is not None and len(matches) >= limit:
                break
        return matches

    def set_starred(self, question_id: int, is_starred: bool) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                UPDATE question_state
                SET is_starred = ?, updated_at = ?
                WHERE question_id = ?
                """,
                (1 if is_starred else 0, _now(), question_id),
            )

    def record_attempt(
        self,
        question_id: int,
        *,
        mode: str,
        selected_answer: str,
        is_correct: bool,
        exam_id: str | None = None,
        round_id: int | None = None,
        practice_round_id: int | None = None,
        correct_answer: str = "",
    ) -> None:
        now = _now()
        with self.connect() as conn:
            if practice_round_id is None:
                self._insert_attempt(
                    conn,
                    question_id,
                    mode=mode,
                    selected_answer=selected_answer,
                    is_correct=is_correct,
                    exam_id=exam_id,
                    round_id=round_id,
                    practice_round_id=None,
                    now=now,
                )
                self._apply_question_state_delta(
                    conn,
                    question_id,
                    selected_answer=selected_answer,
                    is_correct=is_correct,
                    wrong_delta=0 if is_correct else 1,
                    correct_delta=1 if is_correct else 0,
                    now=now,
                )
                self._sync_wrong_round_item(
                    conn,
                    round_id,
                    question_id,
                    selected_answer=selected_answer,
                    correct_answer=correct_answer,
                    is_correct=is_correct,
                    now=now,
                )
                return
            self._record_practice_round_attempt(
                conn,
                practice_round_id,
                question_id,
                mode=mode,
                selected_answer=selected_answer,
                is_correct=is_correct,
                exam_id=exam_id,
                round_id=round_id,
                correct_answer=correct_answer,
                now=now,
            )

    def _insert_attempt(
        self,
        conn: sqlite3.Connection,
        question_id: int,
        *,
        mode: str,
        selected_answer: str,
        is_correct: bool,
        exam_id: str | None,
        round_id: int | None,
        practice_round_id: int | None,
        now: str,
    ) -> None:
        conn.execute(
            """
            INSERT INTO attempts(
                question_id, round_id, practice_round_id, mode,
                selected_answer, is_correct, exam_id, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                question_id,
                round_id,
                practice_round_id,
                mode,
                selected_answer,
                1 if is_correct else 0,
                exam_id,
                now,
            ),
        )

    def _upsert_practice_attempt(
        self,
        conn: sqlite3.Connection,
        question_id: int,
        *,
        mode: str,
        selected_answer: str,
        is_correct: bool,
        exam_id: str | None,
        round_id: int | None,
        practice_round_id: int,
        now: str,
    ) -> None:
        row = conn.execute(
            """
            SELECT id
            FROM attempts
            WHERE practice_round_id = ? AND question_id = ?
            ORDER BY id DESC
            LIMIT 1
            """,
            (practice_round_id, question_id),
        ).fetchone()
        if row is None:
            self._insert_attempt(
                conn,
                question_id,
                mode=mode,
                selected_answer=selected_answer,
                is_correct=is_correct,
                exam_id=exam_id,
                round_id=round_id,
                practice_round_id=practice_round_id,
                now=now,
            )
            return
        conn.execute(
            """
            UPDATE attempts
            SET round_id = ?,
                mode = ?,
                selected_answer = ?,
                is_correct = ?,
                exam_id = ?,
                created_at = ?
            WHERE id = ?
            """,
            (
                round_id,
                mode,
                selected_answer,
                1 if is_correct else 0,
                exam_id,
                now,
                row["id"],
            ),
        )

    def _apply_question_state_delta(
        self,
        conn: sqlite3.Connection,
        question_id: int,
        *,
        selected_answer: str,
        is_correct: bool,
        wrong_delta: int,
        correct_delta: int,
        now: str,
    ) -> None:
        conn.execute(
            """
            UPDATE question_state
            SET wrong_count = MAX(wrong_count + ?, 0),
                correct_count = MAX(correct_count + ?, 0),
                last_answer = ?,
                last_correct = ?,
                updated_at = ?
            WHERE question_id = ?
            """,
            (
                wrong_delta,
                correct_delta,
                selected_answer,
                1 if is_correct else 0,
                now,
                question_id,
            ),
        )

    def _sync_wrong_round_item(
        self,
        conn: sqlite3.Connection,
        round_id: int | None,
        question_id: int,
        *,
        selected_answer: str,
        correct_answer: str,
        is_correct: bool,
        now: str,
    ) -> None:
        if round_id is None:
            return
        if not is_correct:
            conn.execute(
                """
                INSERT INTO wrong_round_items(round_id, question_id, selected_answer, correct_answer, created_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(round_id, question_id) DO UPDATE SET
                    selected_answer = excluded.selected_answer,
                    correct_answer = excluded.correct_answer,
                    created_at = excluded.created_at
                """,
                (round_id, question_id, selected_answer, correct_answer, now),
            )
        conn.execute(
            """
            UPDATE wrong_rounds
            SET wrong_count = (
                SELECT COUNT(*) FROM wrong_round_items WHERE round_id = ?
            )
            WHERE id = ?
            """,
            (round_id, round_id),
        )

    def _record_practice_round_attempt(
        self,
        conn: sqlite3.Connection,
        practice_round_id: int,
        question_id: int,
        *,
        mode: str,
        selected_answer: str,
        is_correct: bool,
        exam_id: str | None,
        round_id: int | None,
        correct_answer: str,
        now: str,
    ) -> None:
        round_row = conn.execute(
            "SELECT wrong_round_id, parent_round_id FROM practice_rounds WHERE id = ?",
            (practice_round_id,),
        ).fetchone()
        if round_row is not None and round_id is None:
            round_id = round_row["wrong_round_id"]
        state_row = conn.execute(
            """
            SELECT *
            FROM practice_round_questions
            WHERE practice_round_id = ? AND question_id = ?
            """,
            (practice_round_id, question_id),
        ).fetchone()
        if state_row is None:
            sort_row = conn.execute(
                """
                SELECT COALESCE(MAX(sort_order), 0) + 1 AS next_order
                FROM practice_round_questions
                WHERE practice_round_id = ?
                """,
                (practice_round_id,),
            ).fetchone()
            conn.execute(
                """
                INSERT INTO practice_round_questions(
                    practice_round_id, question_id, sort_order, selected_answer,
                    is_submitted, is_correct, updated_at
                )
                VALUES (?, ?, ?, '', 0, NULL, ?)
                """,
                (practice_round_id, question_id, int(sort_row["next_order"]), now),
            )
            state_row = conn.execute(
                """
                SELECT *
                FROM practice_round_questions
                WHERE practice_round_id = ? AND question_id = ?
                """,
                (practice_round_id, question_id),
            ).fetchone()
        self._insert_attempt(
            conn,
            question_id,
            mode=mode,
            selected_answer=selected_answer,
            is_correct=is_correct,
            exam_id=exam_id,
            round_id=round_id,
            practice_round_id=practice_round_id,
            now=now,
        )
        self._apply_question_state_delta(
            conn,
            question_id,
            selected_answer=selected_answer,
            is_correct=is_correct,
            wrong_delta=0 if is_correct else 1,
            correct_delta=1 if is_correct else 0,
            now=now,
        )
        self._sync_wrong_round_item(
            conn,
            round_id,
            question_id,
            selected_answer=selected_answer,
            correct_answer=correct_answer,
            is_correct=is_correct,
            now=now,
        )
        conn.execute(
            """
            UPDATE practice_round_questions
            SET selected_answer = ?,
                is_submitted = 1,
                is_correct = ?,
                ever_wrong = CASE WHEN ? = 0 THEN 1 ELSE ever_wrong END,
                wrong_attempt_count = wrong_attempt_count + CASE WHEN ? = 0 THEN 1 ELSE 0 END,
                first_wrong_answer = CASE
                    WHEN ? = 0 AND first_wrong_answer = '' THEN ?
                    ELSE first_wrong_answer
                END,
                last_wrong_answer = CASE WHEN ? = 0 THEN ? ELSE last_wrong_answer END,
                corrected_at = CASE
                    WHEN ? = 0 THEN NULL
                    WHEN ever_wrong = 1 THEN ?
                    ELSE corrected_at
                END,
                updated_at = ?
            WHERE practice_round_id = ? AND question_id = ?
            """,
            (
                selected_answer,
                1 if is_correct else 0,
                1 if is_correct else 0,
                1 if is_correct else 0,
                1 if is_correct else 0,
                selected_answer,
                1 if is_correct else 0,
                selected_answer,
                1 if is_correct else 0,
                now,
                now,
                practice_round_id,
                question_id,
            ),
        )
        self._propagate_correction_to_ancestors(
            conn,
            practice_round_id,
            question_id,
            is_correct=is_correct,
            now=now,
        )
        conn.execute(
            """
            UPDATE practice_rounds
            SET updated_at = ?,
                status = CASE
                    WHEN (
                        SELECT COUNT(*) FROM practice_round_questions q
                        WHERE q.practice_round_id = practice_rounds.id
                          AND q.is_submitted = 1
                    ) >= total_count THEN 'completed'
                    ELSE status
                END,
                completed_at = CASE
                    WHEN (
                        SELECT COUNT(*) FROM practice_round_questions q
                        WHERE q.practice_round_id = practice_rounds.id
                          AND q.is_submitted = 1
                    ) >= total_count THEN COALESCE(completed_at, ?)
                    ELSE completed_at
                END
            WHERE id = ?
            """,
            (now, now, practice_round_id),
        )

    def _propagate_correction_to_ancestors(
        self,
        conn: sqlite3.Connection,
        practice_round_id: int,
        question_id: int,
        *,
        is_correct: bool,
        now: str,
    ) -> None:
        current_round_id = practice_round_id
        visited: set[int] = set()
        while current_round_id not in visited:
            visited.add(current_round_id)
            row = conn.execute(
                "SELECT parent_round_id FROM practice_rounds WHERE id = ?",
                (current_round_id,),
            ).fetchone()
            if row is None or row["parent_round_id"] is None:
                break
            parent_round_id = int(row["parent_round_id"])
            conn.execute(
                """
                UPDATE practice_round_questions
                SET corrected_at = ?
                WHERE practice_round_id = ?
                  AND question_id = ?
                  AND ever_wrong = 1
                """,
                (now if is_correct else None, parent_round_id, question_id),
            )
            current_round_id = parent_round_id

    def stats(self) -> dict[str, int]:
        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT
                    (SELECT COUNT(*) FROM questions) AS total_questions,
                    (SELECT COUNT(*) FROM categories) AS total_categories,
                    (SELECT COUNT(*) FROM question_state WHERE wrong_count > 0) AS wrong_questions,
                    (SELECT COUNT(*) FROM question_state WHERE is_starred = 1) AS starred_questions
                """
            ).fetchone()
            return dict(row)

    def get_setting(self, key: str, default: str = "") -> str:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT value FROM settings WHERE key = ?",
                (key,),
            ).fetchone()
            return row["value"] if row else default

    def get_setting_int(self, key: str, default: int) -> int:
        raw = self.get_setting(key, str(default))
        try:
            return int(str(raw).strip())
        except (TypeError, ValueError):
            return default

    def set_setting(self, key: str, value: str) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO settings(key, value, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
                """,
                (key, value, _now()),
            )

    def create_practice_round(
        self,
        category_id: int | None,
        *,
        source: str,
        title: str,
        question_ids: Sequence[int],
        wrong_round_id: int | None = None,
        source_wrong_round_id: int | None = None,
        parent_round_id: int | None = None,
        current_index: int = 0,
        round_number: int | None = None,
    ) -> int:
        if source not in {"practice", "wrong", "exam"}:
            raise ValueError("练习轮次来源无效")
        if not question_ids:
            raise ValueError("练习轮次必须包含题目")
        now = _now()
        with self.connect() as conn:
            if parent_round_id is None and source_wrong_round_id is not None:
                parent_row = conn.execute(
                    "SELECT id FROM practice_rounds WHERE wrong_round_id = ? ORDER BY id LIMIT 1",
                    (source_wrong_round_id,),
                ).fetchone()
                if parent_row is not None:
                    parent_round_id = int(parent_row["id"])
            next_round = (
                int(round_number)
                if round_number is not None
                else self._next_practice_round_number(
                    conn,
                    category_id,
                    source=source,
                    source_wrong_round_id=source_wrong_round_id,
                )
            )
            cursor = conn.execute(
                """
                INSERT INTO practice_rounds(
                    category_id, source, wrong_round_id, source_wrong_round_id,
                    parent_round_id, round_kind, round_number, title, total_count,
                    current_index, status, visible_in_wrongbook,
                    created_at, updated_at, completed_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'in_progress', 1, ?, ?, NULL)
                """,
                (
                    category_id,
                    "wrong" if source == "wrong" else "practice",
                    wrong_round_id,
                    source_wrong_round_id,
                    parent_round_id,
                    source,
                    next_round,
                    title,
                    len(question_ids),
                    max(0, min(len(question_ids) - 1, int(current_index))),
                    now,
                    now,
                ),
            )
            practice_round_id = int(cursor.lastrowid)
            for sort_order, question_id in enumerate(question_ids, start=1):
                conn.execute(
                    """
                    INSERT INTO practice_round_questions(
                        practice_round_id, question_id, sort_order, selected_answer,
                        is_submitted, is_correct, updated_at
                    )
                    VALUES (?, ?, ?, '', 0, NULL, ?)
                    """,
                    (practice_round_id, int(question_id), sort_order, now),
                )
            return practice_round_id

    def list_practice_rounds(
        self,
        *,
        category_id: int | None | object = _FILTER_UNSET,
        source: str | None = None,
        source_wrong_round_id: int | None | object = _FILTER_UNSET,
        parent_round_id: int | None | object = _FILTER_UNSET,
    ) -> list[PracticeRound]:
        with self.connect() as conn:
            clauses: list[str] = []
            params: list[object] = []
            if category_id is not _FILTER_UNSET:
                if category_id is None:
                    clauses.append("r.category_id IS NULL")
                else:
                    clauses.append("r.category_id = ?")
                    params.append(category_id)
            if source is not None:
                clauses.append("r.round_kind = ?")
                params.append(source)
            if source_wrong_round_id is not _FILTER_UNSET:
                if source_wrong_round_id is None:
                    clauses.append("r.source_wrong_round_id IS NULL")
                else:
                    clauses.append("r.source_wrong_round_id = ?")
                    params.append(source_wrong_round_id)
            if parent_round_id is not _FILTER_UNSET:
                if parent_round_id is None:
                    clauses.append("r.parent_round_id IS NULL")
                else:
                    clauses.append("r.parent_round_id = ?")
                    params.append(parent_round_id)
            where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
            rows = conn.execute(
                f"""
                SELECT r.*,
                       (
                           SELECT COUNT(*)
                           FROM practice_round_questions q
                           WHERE q.practice_round_id = r.id AND q.is_submitted = 1
                       ) AS answered_count,
                       (
                           SELECT COUNT(*)
                           FROM practice_round_questions q
                           WHERE q.practice_round_id = r.id AND q.ever_wrong = 1
                       ) AS wrong_question_count,
                       (
                           SELECT COUNT(*)
                           FROM practice_round_questions q
                           WHERE q.practice_round_id = r.id
                             AND q.ever_wrong = 1 AND q.corrected_at IS NULL
                       ) AS pending_correction_count,
                       (
                           SELECT COUNT(*)
                           FROM practice_round_questions q
                           WHERE q.practice_round_id = r.id
                             AND q.ever_wrong = 1 AND q.corrected_at IS NOT NULL
                       ) AS corrected_count
                FROM practice_rounds r
                {where}
                ORDER BY r.round_number DESC, r.id DESC
                """,
                params,
            ).fetchall()
            return [self._row_to_practice_round(conn, row) for row in rows]

    def get_practice_round(self, practice_round_id: int) -> PracticeRound | None:
        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT r.*,
                       (
                           SELECT COUNT(*)
                           FROM practice_round_questions q
                           WHERE q.practice_round_id = r.id AND q.is_submitted = 1
                       ) AS answered_count,
                       (
                           SELECT COUNT(*) FROM practice_round_questions q
                           WHERE q.practice_round_id = r.id AND q.ever_wrong = 1
                       ) AS wrong_question_count,
                       (
                           SELECT COUNT(*) FROM practice_round_questions q
                           WHERE q.practice_round_id = r.id
                             AND q.ever_wrong = 1 AND q.corrected_at IS NULL
                       ) AS pending_correction_count,
                       (
                           SELECT COUNT(*) FROM practice_round_questions q
                           WHERE q.practice_round_id = r.id
                             AND q.ever_wrong = 1 AND q.corrected_at IS NOT NULL
                       ) AS corrected_count
                FROM practice_rounds r
                WHERE r.id = ?
                """,
                (practice_round_id,),
            ).fetchone()
            return self._row_to_practice_round(conn, row) if row else None

    def get_practice_round_questions(self, practice_round_id: int) -> list[Question]:
        state = self.get_practice_round_state(practice_round_id)
        return state[1] if state is not None else []

    def get_practice_round_question_ids(
        self,
        practice_round_ids: Sequence[int],
    ) -> dict[int, tuple[int, ...]]:
        """批量返回多个刷题轮次中有序的题目 ID。"""
        round_ids = tuple(dict.fromkeys(int(round_id) for round_id in practice_round_ids))
        if not round_ids:
            return {}
        placeholders = ",".join("?" for _ in round_ids)
        with self.connect() as conn:
            rows = conn.execute(
                f"""
                SELECT practice_round_id, question_id
                FROM practice_round_questions
                WHERE practice_round_id IN ({placeholders})
                ORDER BY practice_round_id, sort_order
                """,
                round_ids,
            ).fetchall()
        grouped: dict[int, list[int]] = {round_id: [] for round_id in round_ids}
        for row in rows:
            grouped[int(row["practice_round_id"])].append(int(row["question_id"]))
        return {
            round_id: tuple(question_ids)
            for round_id, question_ids in grouped.items()
        }

    def get_practice_round_state(
        self,
        practice_round_id: int,
    ) -> tuple[PracticeRound, list[Question], dict[int, str], set[int], dict[int, bool]] | None:
        with self.connect() as conn:
            round_row = conn.execute(
                """
                SELECT r.*,
                       (
                           SELECT COUNT(*)
                           FROM practice_round_questions q
                           WHERE q.practice_round_id = r.id AND q.is_submitted = 1
                       ) AS answered_count,
                       (
                           SELECT COUNT(*) FROM practice_round_questions q
                           WHERE q.practice_round_id = r.id AND q.ever_wrong = 1
                       ) AS wrong_question_count,
                       (
                           SELECT COUNT(*) FROM practice_round_questions q
                           WHERE q.practice_round_id = r.id
                             AND q.ever_wrong = 1 AND q.corrected_at IS NULL
                       ) AS pending_correction_count,
                       (
                           SELECT COUNT(*) FROM practice_round_questions q
                           WHERE q.practice_round_id = r.id
                             AND q.ever_wrong = 1 AND q.corrected_at IS NOT NULL
                       ) AS corrected_count
                FROM practice_rounds r
                WHERE r.id = ?
                """,
                (practice_round_id,),
            ).fetchone()
            if round_row is None:
                return None
            rows = conn.execute(
                """
                SELECT q.*,
                       COALESCE(s.is_starred, 0) AS is_starred,
                       COALESCE(s.wrong_count, 0) AS wrong_count,
                       (
                           SELECT COUNT(*) FROM practice_round_questions history
                           WHERE history.question_id = q.id AND history.ever_wrong = 1
                       ) AS wrong_round_count,
                       COALESCE(s.correct_count, 0) AS correct_count,
                       s.last_correct AS last_correct,
                       p.selected_answer AS practice_selected_answer,
                       p.is_submitted AS practice_is_submitted,
                       p.is_correct AS practice_is_correct
                FROM practice_round_questions p
                JOIN questions q ON q.id = p.question_id
                LEFT JOIN question_state s ON s.question_id = q.id
                WHERE p.practice_round_id = ?
                ORDER BY p.sort_order
                """,
                (practice_round_id,),
            ).fetchall()
            questions = [self._row_to_question(conn, row) for row in rows]
            answers: dict[int, str] = {}
            answered_question_ids: set[int] = set()
            question_results: dict[int, bool] = {}
            for row in rows:
                question_id = int(row["id"])
                selected_answer = str(row["practice_selected_answer"] or "")
                if selected_answer:
                    answers[question_id] = selected_answer
                if row["practice_is_submitted"]:
                    answered_question_ids.add(question_id)
                    if row["practice_is_correct"] is not None:
                        question_results[question_id] = bool(row["practice_is_correct"])
            return (
                self._row_to_practice_round(conn, round_row),
                questions,
                answers,
                answered_question_ids,
                question_results,
            )

    def update_practice_round_progress(
        self,
        practice_round_id: int,
        *,
        current_index: int,
        answers: dict[int, str],
    ) -> None:
        now = _now()
        with self.connect() as conn:
            conn.execute(
                """
                UPDATE practice_rounds
                SET current_index = MAX(?, 0),
                    updated_at = ?
                WHERE id = ?
                """,
                (int(current_index), now, practice_round_id),
            )
            for question_id, selected_answer in answers.items():
                conn.execute(
                    """
                    UPDATE practice_round_questions
                    SET selected_answer = ?,
                        updated_at = ?
                    WHERE practice_round_id = ? AND question_id = ?
                    """,
                    (selected_answer, now, practice_round_id, int(question_id)),
                )

    def clear_practice_rounds(self) -> None:
        with self.connect() as conn:
            conn.execute("DELETE FROM practice_rounds")

    def list_wrongbook_rounds(
        self,
        *,
        category_id: int | None | object = _FILTER_UNSET,
        source: str | None = None,
    ) -> list[PracticeRound]:
        """返回真正出现过错题的统一轮次；空轮次不会进入错题本。"""
        rounds = self.list_practice_rounds(category_id=category_id, source=source)
        return [
            round_item
            for round_item in rounds
            if round_item.visible_in_wrongbook and round_item.wrong_question_count > 0
        ]

    def get_round_wrong_questions(
        self,
        practice_round_id: int,
        *,
        correction_status: str = "all",
    ) -> list[RoundWrongQuestion]:
        if correction_status not in {"all", "pending", "corrected"}:
            raise ValueError("错题订正状态无效")
        status_clause = ""
        if correction_status == "pending":
            status_clause = "AND p.corrected_at IS NULL"
        elif correction_status == "corrected":
            status_clause = "AND p.corrected_at IS NOT NULL"
        with self.connect() as conn:
            rows = conn.execute(
                f"""
                SELECT q.*,
                       COALESCE(s.is_starred, 0) AS is_starred,
                       COALESCE(s.wrong_count, 0) AS wrong_count,
                       (
                           SELECT COUNT(*) FROM practice_round_questions history
                           WHERE history.question_id = q.id AND history.ever_wrong = 1
                       ) AS wrong_round_count,
                       COALESCE(s.correct_count, 0) AS correct_count,
                       s.last_correct AS last_correct,
                       p.wrong_attempt_count AS round_wrong_attempt_count,
                       p.last_wrong_answer AS round_last_wrong_answer,
                       p.corrected_at AS round_corrected_at
                FROM practice_round_questions p
                JOIN questions q ON q.id = p.question_id
                LEFT JOIN question_state s ON s.question_id = q.id
                WHERE p.practice_round_id = ?
                  AND p.ever_wrong = 1
                  {status_clause}
                ORDER BY p.sort_order
                """,
                (practice_round_id,),
            ).fetchall()
            return [
                RoundWrongQuestion(
                    question=self._row_to_question(conn, row),
                    wrong_attempt_count=max(1, int(row["round_wrong_attempt_count"] or 0)),
                    correction_status=(
                        "corrected" if row["round_corrected_at"] is not None else "pending"
                    ),
                    selected_answer=str(row["round_last_wrong_answer"] or ""),
                    correct_answer=str(row["answer_text"] or ""),
                )
                for row in rows
            ]

    def list_round_wrong_rows(self, practice_round_id: int) -> list[WrongQuestionListRow]:
        """一次读取错题列表全部状态，供界面在内存中筛选。"""
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT q.id AS question_id,
                       q.type,
                       p.wrong_attempt_count,
                       p.corrected_at
                FROM practice_round_questions p
                JOIN questions q ON q.id = p.question_id
                WHERE p.practice_round_id = ?
                  AND p.ever_wrong = 1
                ORDER BY p.sort_order
                """,
                (practice_round_id,),
            ).fetchall()
            return [
                WrongQuestionListRow(
                    question_id=int(row["question_id"]),
                    question_type=str(row["type"]),
                    wrong_attempt_count=max(1, int(row["wrong_attempt_count"] or 0)),
                    correction_status=(
                        "corrected" if row["corrected_at"] is not None else "pending"
                    ),
                )
                for row in rows
            ]

    def hide_wrongbook_round(self, practice_round_id: int) -> None:
        """仅从错题本隐藏轮次，保留答题历史和父子轮次关系。"""
        with self.connect() as conn:
            conn.execute(
                "UPDATE practice_rounds SET visible_in_wrongbook = 0 WHERE id = ?",
                (practice_round_id,),
            )

    def mark_practice_round_status(self, practice_round_id: int, status: str) -> None:
        if status not in {"in_progress", "completed", "abandoned"}:
            raise ValueError("轮次状态无效")
        now = _now()
        with self.connect() as conn:
            conn.execute(
                """
                UPDATE practice_rounds
                SET status = ?,
                    completed_at = CASE
                        WHEN ? = 'completed' THEN COALESCE(completed_at, ?)
                        ELSE completed_at
                    END,
                    updated_at = ?
                WHERE id = ?
                """,
                (status, status, now, now, practice_round_id),
            )

    def create_wrong_round(
        self,
        category_id: int | None,
        *,
        source: str,
        total_count: int,
    ) -> int:
        with self.connect() as conn:
            if category_id is None:
                row = conn.execute(
                    """
                    SELECT COALESCE(MAX(round_number), 0) + 1 AS next_round
                    FROM wrong_rounds
                    WHERE category_id IS NULL AND source = ?
                    """,
                    (source,),
                ).fetchone()
            else:
                row = conn.execute(
                    """
                    SELECT COALESCE(MAX(round_number), 0) + 1 AS next_round
                    FROM wrong_rounds
                    WHERE category_id = ? AND source = ?
                    """,
                    (category_id, source),
                ).fetchone()
            cursor = conn.execute(
                """
                INSERT INTO wrong_rounds(category_id, source, round_number, total_count, wrong_count, created_at)
                VALUES (?, ?, ?, ?, 0, ?)
                """,
                (category_id, source, int(row["next_round"]), total_count, _now()),
            )
            return int(cursor.lastrowid)

    def list_wrong_rounds(self) -> list[WrongRound]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT *
                FROM wrong_rounds
                WHERE wrong_count > 0
                ORDER BY created_at DESC, id DESC
                """
            ).fetchall()
            return [self._row_to_wrong_round(conn, row) for row in rows]

    def get_wrong_round(self, round_id: int) -> WrongRound | None:
        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT *
                FROM wrong_rounds
                WHERE id = ?
                """,
                (round_id,),
            ).fetchone()
            return self._row_to_wrong_round(conn, row) if row else None

    def get_wrong_round_questions(self, round_id: int) -> list[Question]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT q.*,
                       COALESCE(s.is_starred, 0) AS is_starred,
                       COALESCE(s.wrong_count, 0) AS wrong_count,
                       (
                           SELECT COUNT(*) FROM practice_round_questions history
                           WHERE history.question_id = q.id AND history.ever_wrong = 1
                       ) AS wrong_round_count,
                       COALESCE(s.correct_count, 0) AS correct_count,
                       s.last_correct AS last_correct
                FROM wrong_round_items i
                JOIN questions q ON q.id = i.question_id
                LEFT JOIN question_state s ON s.question_id = q.id
                WHERE i.round_id = ?
                ORDER BY i.id
                """,
                (round_id,),
            ).fetchall()
            return [self._row_to_question(conn, row) for row in rows]

    def delete_wrong_round(self, round_id: int) -> None:
        with self.connect() as conn:
            conn.execute("DELETE FROM wrong_rounds WHERE id = ?", (round_id,))

    def clear_wrong_rounds(self) -> None:
        with self.connect() as conn:
            conn.execute("DELETE FROM wrong_rounds")

    def _refresh_wrong_round_counts(self, conn: sqlite3.Connection) -> None:
        conn.execute(
            """
            UPDATE wrong_rounds
            SET wrong_count = (
                SELECT COUNT(*) FROM wrong_round_items
                WHERE wrong_round_items.round_id = wrong_rounds.id
            )
            """
        )

    def _next_practice_round_number(
        self,
        conn: sqlite3.Connection,
        category_id: int | None,
        *,
        source: str,
        source_wrong_round_id: int | None,
    ) -> int:
        if category_id is None:
            row = conn.execute(
                """
                SELECT COALESCE(MAX(round_number), 0) + 1 AS next_round
                FROM practice_rounds
                WHERE category_id IS NULL
                """,
            ).fetchone()
        else:
            row = conn.execute(
                """
                SELECT COALESCE(MAX(round_number), 0) + 1 AS next_round
                FROM practice_rounds
                WHERE category_id = ?
                """,
                (category_id,),
            ).fetchone()
        return int(row["next_round"])

    def _copy_name(
        self,
        conn: sqlite3.Connection,
        parent_id: int | None,
        base_name: str,
    ) -> str:
        existing_rows = (
            conn.execute(
                "SELECT name FROM categories WHERE parent_id IS NULL",
            ).fetchall()
            if parent_id is None
            else conn.execute(
                "SELECT name FROM categories WHERE parent_id = ?",
                (parent_id,),
            ).fetchall()
        )
        existing = {row["name"] for row in existing_rows}
        candidate = f"{base_name} 副本"
        suffix = 2
        while candidate in existing:
            candidate = f"{base_name} 副本 {suffix}"
            suffix += 1
        return candidate

    def _unique_category_name(
        self,
        conn: sqlite3.Connection,
        parent_id: int | None,
        base_name: str,
    ) -> str:
        existing_rows = (
            conn.execute(
                "SELECT name FROM categories WHERE parent_id IS NULL",
            ).fetchall()
            if parent_id is None
            else conn.execute(
                "SELECT name FROM categories WHERE parent_id = ?",
                (parent_id,),
            ).fetchall()
        )
        existing = {row["name"] for row in existing_rows}
        if base_name not in existing:
            return base_name
        suffix = 2
        candidate = f"{base_name} {suffix}"
        while candidate in existing:
            suffix += 1
            candidate = f"{base_name} {suffix}"
        return candidate

    def _copy_category_tree(
        self,
        conn: sqlite3.Connection,
        source_category_id: int,
        new_parent_id: int | None,
        new_name: str | None = None,
    ) -> int:
        source = conn.execute(
            "SELECT * FROM categories WHERE id = ?",
            (source_category_id,),
        ).fetchone()
        if source is None:
            raise ValueError("要复制的目录不存在")
        cursor = conn.execute(
            """
            INSERT INTO categories(name, parent_id, source_file, description, notes, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                new_name or source["name"],
                new_parent_id,
                source["source_file"],
                source["description"] or "",
                source["notes"] or "",
                _now(),
            ),
        )
        copied_category_id = int(cursor.lastrowid)
        self._copy_category_questions(conn, source_category_id, copied_category_id)
        child_rows = conn.execute(
            "SELECT id FROM categories WHERE parent_id = ? ORDER BY id",
            (source_category_id,),
        ).fetchall()
        for child in child_rows:
            self._copy_category_tree(conn, int(child["id"]), copied_category_id)
        return copied_category_id

    def _copy_category_questions(
        self,
        conn: sqlite3.Connection,
        source_category_id: int,
        copied_category_id: int,
    ) -> None:
        question_rows = conn.execute(
            "SELECT * FROM questions WHERE category_id = ? ORDER BY id",
            (source_category_id,),
        ).fetchall()
        now = _now()
        for question in question_rows:
            cursor = conn.execute(
                """
                INSERT INTO questions(category_id, type, stem, answer_text, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    copied_category_id,
                    question["type"],
                    question["stem"],
                    question["answer_text"],
                    now,
                ),
            )
            copied_question_id = int(cursor.lastrowid)
            option_rows = conn.execute(
                "SELECT * FROM options WHERE question_id = ? ORDER BY sort_order, label",
                (question["id"],),
            ).fetchall()
            for option in option_rows:
                conn.execute(
                    """
                    INSERT INTO options(question_id, label, content, sort_order)
                    VALUES (?, ?, ?, ?)
                    """,
                    (
                        copied_question_id,
                        option["label"],
                        option["content"],
                        option["sort_order"],
                    ),
                )
            self._copy_question_images(conn, int(question["id"]), copied_question_id, now)
            conn.execute(
                """
                INSERT INTO question_state(question_id, updated_at)
                VALUES (?, ?)
                """,
                (copied_question_id, now),
            )

    def _copy_questions_by_id(
        self,
        conn: sqlite3.Connection,
        question_ids: Sequence[int],
        copied_category_id: int,
        *,
        starred: bool = False,
    ) -> None:
        placeholders = ",".join("?" for _ in question_ids)
        question_rows = conn.execute(
            f"SELECT * FROM questions WHERE id IN ({placeholders}) ORDER BY id",
            tuple(question_ids),
        ).fetchall()
        now = _now()
        for question in question_rows:
            cursor = conn.execute(
                """
                INSERT INTO questions(category_id, type, stem, answer_text, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    copied_category_id,
                    question["type"],
                    question["stem"],
                    question["answer_text"],
                    now,
                ),
            )
            copied_question_id = int(cursor.lastrowid)
            option_rows = conn.execute(
                "SELECT * FROM options WHERE question_id = ? ORDER BY sort_order, label",
                (question["id"],),
            ).fetchall()
            for option in option_rows:
                conn.execute(
                    """
                    INSERT INTO options(question_id, label, content, sort_order)
                    VALUES (?, ?, ?, ?)
                    """,
                    (
                        copied_question_id,
                        option["label"],
                        option["content"],
                        option["sort_order"],
                    ),
                )
            self._copy_question_images(conn, int(question["id"]), copied_question_id, now)
            conn.execute(
                """
                INSERT INTO question_state(question_id, is_starred, updated_at)
                VALUES (?, ?, ?)
                """,
                (copied_question_id, 1 if starred else 0, now),
            )

    def _save_question_image(
        self,
        conn: sqlite3.Connection,
        question_id: int,
        image,
        sort_order: int,
        created_at: str,
    ) -> None:
        data = bytes(image.data)
        if not data:
            return
        path = self._new_media_path(question_id, sort_order, image.name, data)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        conn.execute(
            """
            INSERT INTO question_images(question_id, image_path, sort_order, created_at)
            VALUES (?, ?, ?, ?)
            """,
            (question_id, self._relative_media_path(path), sort_order, created_at),
        )

    def _copy_question_images(
        self,
        conn: sqlite3.Connection,
        source_question_id: int,
        copied_question_id: int,
        created_at: str,
    ) -> None:
        rows = conn.execute(
            """
            SELECT *
            FROM question_images
            WHERE question_id = ?
            ORDER BY sort_order, id
            """,
            (source_question_id,),
        ).fetchall()
        for row in rows:
            image_path = self._copy_existing_image(
                str(row["image_path"]),
                copied_question_id,
                int(row["sort_order"]),
            )
            conn.execute(
                """
                INSERT INTO question_images(question_id, image_path, sort_order, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (copied_question_id, image_path, row["sort_order"], created_at),
            )

    def _copy_existing_image(
        self,
        image_path: str,
        question_id: int,
        sort_order: int,
    ) -> str:
        source = self.resolve_media_path(image_path)
        if not source.exists():
            return image_path
        data = source.read_bytes()
        target = self._new_media_path(question_id, sort_order, source.name, data)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        return self._relative_media_path(target)

    def _new_media_path(
        self,
        question_id: int,
        sort_order: int,
        name: str,
        data: bytes,
    ) -> Path:
        suffix = Path(name).suffix.lower()
        if suffix not in {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"}:
            suffix = ".png"
        digest = hashlib.sha256(data).hexdigest()[:12]
        return self.media_root / f"q{question_id}_{sort_order}_{digest}{suffix}"

    def _relative_media_path(self, path: Path) -> str:
        try:
            return path.relative_to(self._storage_root).as_posix()
        except ValueError:
            return str(path)

    def _remove_unreferenced_media_files(
        self,
        conn: sqlite3.Connection,
        image_paths: Sequence[str],
    ) -> None:
        for image_path in set(image_paths):
            still_used = conn.execute(
                "SELECT 1 FROM question_images WHERE image_path = ? LIMIT 1",
                (image_path,),
            ).fetchone()
            if still_used is None:
                self._delete_media_file(image_path)

    def _delete_media_file(self, image_path: str) -> None:
        path = self.resolve_media_path(image_path)
        try:
            path.resolve().relative_to(self._storage_root.resolve())
        except ValueError:
            return
        try:
            path.unlink(missing_ok=True)
        except OSError:
            return

    def _get_or_create_category(
        self,
        conn: sqlite3.Connection,
        path_parts: Iterable[str],
        source_file: str | None = None,
    ) -> int:
        parent_id: int | None = None
        category_id: int | None = None
        for raw_part in path_parts:
            name = raw_part.strip()
            if not name:
                continue
            if parent_id is None:
                row = conn.execute(
                    "SELECT id FROM categories WHERE parent_id IS NULL AND name = ?",
                    (name,),
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT id FROM categories WHERE parent_id = ? AND name = ?",
                    (parent_id, name),
                ).fetchone()
            if row:
                category_id = int(row["id"])
            else:
                cursor = conn.execute(
                    """
                    INSERT INTO categories(name, parent_id, source_file, created_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    (name, parent_id, source_file, _now()),
                )
                category_id = int(cursor.lastrowid)
            parent_id = category_id
        if category_id is None:
            return self._get_or_create_category(conn, ("未分类",), source_file)
        return category_id

    def _descendant_category_ids(
        self, conn: sqlite3.Connection, category_id: int
    ) -> list[int]:
        rows = conn.execute(
            """
            WITH RECURSIVE tree(id) AS (
                SELECT id FROM categories WHERE id = ?
                UNION ALL
                SELECT c.id FROM categories c JOIN tree t ON c.parent_id = t.id
            )
            SELECT id FROM tree
            """,
            (category_id,),
        ).fetchall()
        return [int(row["id"]) for row in rows]

    def _row_to_question(self, conn: sqlite3.Connection, row: sqlite3.Row) -> Question:
        option_rows = conn.execute(
            """
            SELECT * FROM options
            WHERE question_id = ?
            ORDER BY sort_order, label
            """,
            (row["id"],),
        ).fetchall()
        options = tuple(
            Option(
                id=option_row["id"],
                question_id=option_row["question_id"],
                label=option_row["label"],
                content=option_row["content"],
                sort_order=option_row["sort_order"],
            )
            for option_row in option_rows
        )
        image_rows = conn.execute(
            """
            SELECT * FROM question_images
            WHERE question_id = ?
            ORDER BY sort_order, id
            """,
            (row["id"],),
        ).fetchall()
        option_images = tuple(
            QuestionImage(
                id=image_row["id"],
                question_id=image_row["question_id"],
                image_path=image_row["image_path"],
                sort_order=image_row["sort_order"],
            )
            for image_row in image_rows
        )
        last_correct = row["last_correct"]
        return Question(
            id=row["id"],
            category_id=row["category_id"],
            question_type=row["type"],
            stem=row["stem"],
            answer_text=row["answer_text"],
            options=options,
            option_images=option_images,
            is_starred=bool(row["is_starred"]),
            wrong_count=row["wrong_count"],
            wrong_round_count=(
                row["wrong_round_count"] if "wrong_round_count" in row.keys() else 0
            ),
            correct_count=row["correct_count"],
            last_correct=None if last_correct is None else bool(last_correct),
        )

    def _row_to_wrong_round(
        self, conn: sqlite3.Connection, row: sqlite3.Row
    ) -> WrongRound:
        category_path = "全部题目"
        if row["category_id"] is not None:
            category_path = self._category_path(conn, int(row["category_id"]))
        return WrongRound(
            id=row["id"],
            category_id=row["category_id"],
            category_path=category_path,
            round_number=row["round_number"],
            source=row["source"],
            total_count=row["total_count"],
            wrong_count=row["wrong_count"],
            created_at=row["created_at"],
        )

    def _row_to_practice_round(
        self, conn: sqlite3.Connection, row: sqlite3.Row
    ) -> PracticeRound:
        category_path = "全部题目"
        if row["category_id"] is not None:
            category_path = self._category_path(conn, int(row["category_id"]))
        return PracticeRound(
            id=row["id"],
            category_id=row["category_id"],
            category_path=category_path,
            source=row["round_kind"],
            wrong_round_id=row["wrong_round_id"],
            source_wrong_round_id=row["source_wrong_round_id"],
            parent_round_id=row["parent_round_id"],
            round_number=row["round_number"],
            title=row["title"],
            total_count=row["total_count"],
            answered_count=row["answered_count"],
            wrong_question_count=row["wrong_question_count"],
            pending_correction_count=row["pending_correction_count"],
            corrected_count=row["corrected_count"],
            current_index=row["current_index"],
            status=row["status"],
            visible_in_wrongbook=bool(row["visible_in_wrongbook"]),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            completed_at=row["completed_at"],
        )

    def _category_path(self, conn: sqlite3.Connection, category_id: int) -> str:
        names: list[str] = []
        current_id: int | None = category_id
        while current_id is not None:
            row = conn.execute(
                "SELECT name, parent_id FROM categories WHERE id = ?",
                (current_id,),
            ).fetchone()
            if row is None:
                break
            names.append(row["name"])
            current_id = row["parent_id"]
        return " / ".join(reversed(names)) if names else "未分类"

    def _migrate_schema(self, conn: sqlite3.Connection) -> None:
        self._migrate_question_type_constraint(conn)
        conn.execute("DROP TABLE IF EXISTS ai_cache")
        conn.execute("DELETE FROM settings WHERE key LIKE 'ai_%'")

        category_columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(categories)").fetchall()
        }
        if "description" not in category_columns:
            conn.execute("ALTER TABLE categories ADD COLUMN description TEXT NOT NULL DEFAULT ''")
        if "notes" not in category_columns:
            conn.execute("ALTER TABLE categories ADD COLUMN notes TEXT NOT NULL DEFAULT ''")

        attempt_columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(attempts)").fetchall()
        }
        if "round_id" not in attempt_columns:
            conn.execute(
                "ALTER TABLE attempts ADD COLUMN round_id INTEGER REFERENCES wrong_rounds(id) ON DELETE SET NULL"
            )
        if "practice_round_id" not in attempt_columns:
            conn.execute(
                "ALTER TABLE attempts ADD COLUMN practice_round_id INTEGER REFERENCES practice_rounds(id) ON DELETE SET NULL"
            )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_attempts_practice_round ON attempts(practice_round_id)"
        )

        round_columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(practice_rounds)").fetchall()
        }
        round_migrations = {
            "parent_round_id": (
                "ALTER TABLE practice_rounds ADD COLUMN parent_round_id INTEGER "
                "REFERENCES practice_rounds(id) ON DELETE SET NULL"
            ),
            "round_kind": (
                "ALTER TABLE practice_rounds ADD COLUMN round_kind TEXT NOT NULL DEFAULT 'practice'"
            ),
            "status": (
                "ALTER TABLE practice_rounds ADD COLUMN status TEXT NOT NULL DEFAULT 'in_progress'"
            ),
            "visible_in_wrongbook": (
                "ALTER TABLE practice_rounds ADD COLUMN visible_in_wrongbook INTEGER NOT NULL DEFAULT 1"
            ),
            "completed_at": "ALTER TABLE practice_rounds ADD COLUMN completed_at TEXT",
        }
        for column, statement in round_migrations.items():
            if column not in round_columns:
                conn.execute(statement)

        question_columns = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(practice_round_questions)").fetchall()
        }
        question_migrations = {
            "ever_wrong": (
                "ALTER TABLE practice_round_questions ADD COLUMN ever_wrong INTEGER NOT NULL DEFAULT 0"
            ),
            "wrong_attempt_count": (
                "ALTER TABLE practice_round_questions ADD COLUMN wrong_attempt_count INTEGER NOT NULL DEFAULT 0"
            ),
            "first_wrong_answer": (
                "ALTER TABLE practice_round_questions ADD COLUMN first_wrong_answer TEXT NOT NULL DEFAULT ''"
            ),
            "last_wrong_answer": (
                "ALTER TABLE practice_round_questions ADD COLUMN last_wrong_answer TEXT NOT NULL DEFAULT ''"
            ),
            "corrected_at": (
                "ALTER TABLE practice_round_questions ADD COLUMN corrected_at TEXT"
            ),
        }
        for column, statement in question_migrations.items():
            if column not in question_columns:
                conn.execute(statement)

        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_practice_rounds_parent ON practice_rounds(parent_round_id)"
        )
        conn.execute(
            "UPDATE practice_rounds SET round_kind = source "
            "WHERE round_kind = 'practice' AND source <> 'practice'"
        )
        migration_row = conn.execute(
            "SELECT value FROM settings WHERE key = 'unified_round_history_v1'"
        ).fetchone()
        if migration_row is None or migration_row["value"] != "1":
            self._migrate_unified_round_history(conn)
            conn.execute(
                """
                INSERT INTO settings(key, value, updated_at)
                VALUES ('unified_round_history_v1', '1', ?)
                ON CONFLICT(key) DO UPDATE SET value = '1', updated_at = excluded.updated_at
                """,
                (_now(),),
            )

    def _migrate_unified_round_history(self, conn: sqlite3.Connection) -> None:
        """将旧错题轮次映射为统一练习轮次，并补齐不可逆的历史字段。"""
        self._materialize_legacy_wrong_rounds(conn)

        round_rows = conn.execute(
            "SELECT id, wrong_round_id FROM practice_rounds ORDER BY id"
        ).fetchall()
        for round_row in round_rows:
            practice_round_id = int(round_row["id"])
            legacy_wrong_round_id = round_row["wrong_round_id"]
            question_rows = conn.execute(
                """
                SELECT *
                FROM practice_round_questions
                WHERE practice_round_id = ?
                ORDER BY sort_order
                """,
                (practice_round_id,),
            ).fetchall()
            for question_row in question_rows:
                question_id = int(question_row["question_id"])
                wrong_attempts = conn.execute(
                    """
                    SELECT selected_answer, created_at
                    FROM attempts
                    WHERE practice_round_id = ? AND question_id = ? AND is_correct = 0
                    ORDER BY id
                    """,
                    (practice_round_id, question_id),
                ).fetchall()
                legacy_item = None
                if legacy_wrong_round_id is not None:
                    legacy_item = conn.execute(
                        """
                        SELECT selected_answer, created_at
                        FROM wrong_round_items
                        WHERE round_id = ? AND question_id = ?
                        """,
                        (legacy_wrong_round_id, question_id),
                    ).fetchone()
                historical_wrong_count = len(wrong_attempts)
                if historical_wrong_count == 0 and legacy_item is not None:
                    historical_wrong_count = 1
                wrong_count = max(
                    int(question_row["wrong_attempt_count"] or 0),
                    historical_wrong_count,
                )
                if wrong_count <= 0:
                    continue
                first_wrong = str(question_row["first_wrong_answer"] or "")
                last_wrong = str(question_row["last_wrong_answer"] or "")
                if wrong_attempts:
                    first_wrong = first_wrong or str(wrong_attempts[0]["selected_answer"] or "")
                    last_wrong = str(wrong_attempts[-1]["selected_answer"] or "") or last_wrong
                elif legacy_item is not None:
                    first_wrong = first_wrong or str(legacy_item["selected_answer"] or "")
                    last_wrong = str(legacy_item["selected_answer"] or "") or last_wrong
                corrected_at = question_row["corrected_at"]
                if bool(question_row["is_correct"]):
                    corrected_at = corrected_at or question_row["updated_at"]
                conn.execute(
                    """
                    UPDATE practice_round_questions
                    SET ever_wrong = 1,
                        wrong_attempt_count = ?,
                        first_wrong_answer = ?,
                        last_wrong_answer = ?,
                        corrected_at = ?
                    WHERE id = ?
                    """,
                    (
                        wrong_count,
                        first_wrong,
                        last_wrong,
                        corrected_at,
                        question_row["id"],
                    ),
                )

        conn.execute(
            """
            UPDATE practice_rounds AS child
            SET parent_round_id = (
                SELECT parent.id
                FROM practice_rounds AS parent
                WHERE parent.wrong_round_id = child.source_wrong_round_id
                ORDER BY parent.id
                LIMIT 1
            )
            WHERE child.parent_round_id IS NULL
              AND child.source_wrong_round_id IS NOT NULL
            """
        )
        conn.execute(
            """
            UPDATE practice_rounds
            SET status = 'completed',
                completed_at = COALESCE(completed_at, updated_at)
            WHERE total_count > 0
              AND (
                  SELECT COUNT(*)
                  FROM practice_round_questions q
                  WHERE q.practice_round_id = practice_rounds.id
                    AND q.is_submitted = 1
              ) >= total_count
            """
        )
        self._renumber_unified_rounds(conn)

    def _materialize_legacy_wrong_rounds(self, conn: sqlite3.Connection) -> None:
        """把尚未关联统一轮次的旧 wrong_rounds 作为只读兼容快照迁入。"""
        legacy_rounds = conn.execute(
            """
            SELECT legacy.*
            FROM wrong_rounds legacy
            WHERE NOT EXISTS (
                SELECT 1 FROM practice_rounds current
                WHERE current.wrong_round_id = legacy.id
            )
            ORDER BY legacy.created_at, legacy.id
            """
        ).fetchall()
        for legacy in legacy_rounds:
            legacy_id = int(legacy["id"])
            attempt_rows = conn.execute(
                """
                SELECT *
                FROM attempts
                WHERE round_id = ?
                ORDER BY id
                """,
                (legacy_id,),
            ).fetchall()
            item_rows = conn.execute(
                """
                SELECT *
                FROM wrong_round_items
                WHERE round_id = ?
                ORDER BY id
                """,
                (legacy_id,),
            ).fetchall()
            question_ids: list[int] = []
            for row in [*attempt_rows, *item_rows]:
                question_id = int(row["question_id"])
                if question_id not in question_ids:
                    question_ids.append(question_id)
            if not question_ids:
                continue

            source = str(legacy["source"] or "practice")
            round_kind = source if source in {"practice", "exam", "wrong"} else "practice"
            storage_source = "wrong" if round_kind == "wrong" else "practice"
            category_id = legacy["category_id"]
            category_path = (
                self._category_path(conn, int(category_id))
                if category_id is not None
                else "全部题目"
            )
            source_label = {"practice": "刷题", "exam": "考试", "wrong": "错题再练"}.get(
                round_kind,
                "练习",
            )
            created_at = str(legacy["created_at"] or _now())
            cursor = conn.execute(
                """
                INSERT INTO practice_rounds(
                    category_id, source, wrong_round_id, source_wrong_round_id,
                    parent_round_id, round_kind, round_number, title, total_count,
                    current_index, status, visible_in_wrongbook,
                    created_at, updated_at, completed_at
                )
                VALUES (?, ?, ?, NULL, NULL, ?, ?, ?, ?, 0, 'completed', 1, ?, ?, ?)
                """,
                (
                    category_id,
                    storage_source,
                    legacy_id,
                    round_kind,
                    int(legacy["round_number"]),
                    f"{category_path} · {source_label}第 {legacy['round_number']} 轮",
                    max(int(legacy["total_count"] or 0), len(question_ids)),
                    created_at,
                    created_at,
                    created_at,
                ),
            )
            practice_round_id = int(cursor.lastrowid)
            for sort_order, question_id in enumerate(question_ids, start=1):
                attempts = [
                    row for row in attempt_rows if int(row["question_id"]) == question_id
                ]
                wrong_item = next(
                    (row for row in item_rows if int(row["question_id"]) == question_id),
                    None,
                )
                latest_attempt = attempts[-1] if attempts else None
                wrong_attempts = [row for row in attempts if not bool(row["is_correct"])]
                wrong_count = len(wrong_attempts)
                if wrong_count == 0 and wrong_item is not None:
                    wrong_count = 1
                ever_wrong = wrong_count > 0
                selected_answer = (
                    str(latest_attempt["selected_answer"] or "")
                    if latest_attempt is not None
                    else str(wrong_item["selected_answer"] or "") if wrong_item is not None else ""
                )
                is_submitted = latest_attempt is not None or wrong_item is not None
                is_correct = (
                    bool(latest_attempt["is_correct"])
                    if latest_attempt is not None
                    else False if wrong_item is not None else None
                )
                first_wrong = (
                    str(wrong_attempts[0]["selected_answer"] or "")
                    if wrong_attempts
                    else str(wrong_item["selected_answer"] or "") if wrong_item is not None else ""
                )
                last_wrong = (
                    str(wrong_attempts[-1]["selected_answer"] or "")
                    if wrong_attempts
                    else str(wrong_item["selected_answer"] or "") if wrong_item is not None else ""
                )
                corrected_at = (
                    str(latest_attempt["created_at"])
                    if ever_wrong and latest_attempt is not None and bool(latest_attempt["is_correct"])
                    else None
                )
                conn.execute(
                    """
                    INSERT INTO practice_round_questions(
                        practice_round_id, question_id, sort_order, selected_answer,
                        is_submitted, is_correct, ever_wrong, wrong_attempt_count,
                        first_wrong_answer, last_wrong_answer, corrected_at, updated_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        practice_round_id,
                        question_id,
                        sort_order,
                        selected_answer,
                        1 if is_submitted else 0,
                        None if is_correct is None else 1 if is_correct else 0,
                        1 if ever_wrong else 0,
                        wrong_count,
                        first_wrong,
                        last_wrong,
                        corrected_at,
                        str(latest_attempt["created_at"])
                        if latest_attempt is not None
                        else created_at,
                    ),
                )

    def _renumber_unified_rounds(self, conn: sqlite3.Connection) -> None:
        categories = conn.execute(
            "SELECT DISTINCT category_id FROM practice_rounds"
        ).fetchall()
        for category in categories:
            category_id = category["category_id"]
            if category_id is None:
                rows = conn.execute(
                    """
                    SELECT id FROM practice_rounds
                    WHERE category_id IS NULL
                    ORDER BY created_at, id
                    """
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT id FROM practice_rounds
                    WHERE category_id = ?
                    ORDER BY created_at, id
                    """,
                    (category_id,),
                ).fetchall()
            for round_number, row in enumerate(rows, start=1):
                conn.execute(
                    "UPDATE practice_rounds SET round_number = ? WHERE id = ?",
                    (round_number, row["id"]),
                )

    def _migrate_legacy_practice_session_state(self, conn: sqlite3.Connection) -> None:
        row = conn.execute(
            "SELECT value FROM settings WHERE key = 'practice_session_state'"
        ).fetchone()
        raw = row["value"] if row else ""
        if not raw:
            return
        try:
            state = json.loads(raw)
        except (TypeError, json.JSONDecodeError):
            return
        try:
            saved_question_ids = [int(item) for item in state.get("question_ids", [])]
        except (TypeError, ValueError):
            return
        if not saved_question_ids:
            return
        placeholders = ",".join("?" for _ in saved_question_ids)
        existing_rows = conn.execute(
            f"SELECT id FROM questions WHERE id IN ({placeholders})",
            tuple(saved_question_ids),
        ).fetchall()
        existing_ids = {int(item["id"]) for item in existing_rows}
        question_ids = [question_id for question_id in saved_question_ids if question_id in existing_ids]
        if not question_ids:
            return
        category_id = state.get("category_id")
        if category_id is not None:
            try:
                category_id = int(category_id)
            except (TypeError, ValueError):
                category_id = None
        wrong_round_id = state.get("round_id")
        if wrong_round_id is not None:
            try:
                wrong_round_id = int(wrong_round_id)
            except (TypeError, ValueError):
                wrong_round_id = None
        if wrong_round_id is not None:
            exists = conn.execute(
                "SELECT id FROM wrong_rounds WHERE id = ?",
                (wrong_round_id,),
            ).fetchone()
            if exists is None:
                wrong_round_id = None
        source = "practice"
        title = str(state.get("title") or "刷题练习")
        now = _now()
        round_number = self._next_practice_round_number(
            conn,
            category_id,
            source=source,
            source_wrong_round_id=None,
        )
        current_index = max(0, min(len(question_ids) - 1, int(state.get("current_index", 0))))
        cursor = conn.execute(
            """
            INSERT INTO practice_rounds(
                category_id, source, wrong_round_id, source_wrong_round_id,
                round_number, title, total_count, current_index, created_at, updated_at
            )
            VALUES (?, ?, ?, NULL, ?, ?, ?, ?, ?, ?)
            """,
            (
                category_id,
                source,
                wrong_round_id,
                round_number,
                title,
                len(question_ids),
                current_index,
                now,
                now,
            ),
        )
        practice_round_id = int(cursor.lastrowid)
        answers = {
            int(key): str(value)
            for key, value in dict(state.get("answers", {})).items()
            if str(value)
        }
        answered_question_ids = {
            int(item) for item in state.get("answered_question_ids", [])
        }
        question_results = {
            int(key): bool(value)
            for key, value in dict(state.get("question_results", {})).items()
        }
        for sort_order, question_id in enumerate(question_ids, start=1):
            submitted = question_id in answered_question_ids
            is_correct = question_results.get(question_id) if submitted else None
            conn.execute(
                """
                INSERT INTO practice_round_questions(
                    practice_round_id, question_id, sort_order, selected_answer,
                    is_submitted, is_correct, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    practice_round_id,
                    question_id,
                    sort_order,
                    answers.get(question_id, ""),
                    1 if submitted else 0,
                    None if is_correct is None else 1 if is_correct else 0,
                    now,
                ),
            )
        conn.execute(
            """
            UPDATE settings
            SET value = '', updated_at = ?
            WHERE key = 'practice_session_state'
            """,
            (now,),
        )

    def _migrate_question_type_constraint(self, conn: sqlite3.Connection) -> None:
        row = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'questions'"
        ).fetchone()
        table_sql = row["sql"] if row else ""
        if not table_sql or "fill_blank" in table_sql:
            return

        conn.execute("PRAGMA foreign_keys = OFF")
        conn.execute("PRAGMA legacy_alter_table = ON")
        conn.execute("ALTER TABLE questions RENAME TO questions_old")
        conn.execute(
            """
            CREATE TABLE questions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                category_id INTEGER NOT NULL REFERENCES categories(id) ON DELETE CASCADE,
                type TEXT NOT NULL CHECK(type IN ('single', 'multiple', 'true_false', 'fill_blank')),
                stem TEXT NOT NULL,
                answer_text TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            INSERT INTO questions(id, category_id, type, stem, answer_text, created_at)
            SELECT id, category_id, type, stem, answer_text, created_at
            FROM questions_old
            """
        )
        conn.execute("DROP TABLE questions_old")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_questions_category ON questions(category_id)")
        conn.execute("PRAGMA legacy_alter_table = OFF")
        conn.commit()
        conn.execute("PRAGMA foreign_keys = ON")


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")
