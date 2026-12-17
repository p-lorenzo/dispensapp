import sqlite3

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlmodel import SQLModel


@pytest.fixture
def alembic(tmp_path, monkeypatch):
    monkeypatch.setenv("DISPENSAPP_DATA_DIR", str(tmp_path))
    from dispensapp import config, db

    config.get_settings.cache_clear()
    db.get_engine.cache_clear()
    yield db.alembic_config()
    db.get_engine().dispose()
    config.get_settings.cache_clear()
    db.get_engine.cache_clear()


def test_existing_data_moves_to_one_household(alembic, tmp_path, monkeypatch):
    monkeypatch.setenv("DISPENSAPP_HOUSEHOLD_SERVINGS", "3")
    command.upgrade(alembic, "0007")
    now = "2026-12-01 10:00:00"
    with sqlite3.connect(tmp_path / "dispensapp.db") as db:
        for uid, name in ((1, "lorenzo"), (2, "giada")):
            db.execute(
                "INSERT INTO user (id, username, display_name, password_hash, created_at)"
                " VALUES (?,?,?,'h',?)",
                (uid, name, name, now),
            )
        db.execute(
            "INSERT INTO product (id, name, label, is_pantry_staple, created_at)"
            " VALUES (1,'ceci','Ceci',0,?)",
            (now,),
        )
        db.execute("INSERT INTO weekplan (id, week_start, created_at) VALUES (1,'2026-12-01',?)", (now,))
        db.execute(
            "INSERT INTO shoppingitem (id, week_plan_id, product_id, amounts, source, for_pets, recipe_ids,"
            " checked, updated_at, created_at) VALUES (1,1,1,'[]','manual',0,'[]',1,?,?)",
            (now, now),
        )
    command.upgrade(alembic, "head")
    with sqlite3.connect(tmp_path / "dispensapp.db") as db:
        assert db.execute("SELECT name, servings, modules FROM household").fetchall() == [
            ("Casa", 3, '["pets", "dinder", "imports"]')
        ]
        assert db.execute("SELECT username, household_id, is_admin FROM user").fetchall() == [
            ("lorenzo", 1, 1),
            ("giada", 1, 0),
        ]
        assert db.execute("SELECT household_id FROM product").fetchall() == [(1,)]
        assert db.execute("SELECT checked FROM shoppingitem").fetchall() == [(1,)]
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
    command.downgrade(alembic, "0007")
    command.upgrade(alembic, "head")


def test_new_installation_has_no_household(alembic, tmp_path):
    command.upgrade(alembic, "head")
    with sqlite3.connect(tmp_path / "dispensapp.db") as db:
        assert db.execute("SELECT count(*) FROM household").fetchone() == (0,)


def test_models_match_the_migrations(alembic):
    from dispensapp import db

    command.upgrade(alembic, "head")
    with db.get_engine().connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), SQLModel.metadata)
    assert diff == []
