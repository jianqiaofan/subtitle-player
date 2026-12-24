from __future__ import annotations

from test_api import auth, make_client, register


def test_listening_library_is_public_and_upload_needs_login(tmp_path):
    with make_client(tmp_path) as client:
        empty = client.get("/api/listening/library")
        assert empty.status_code == 200
        assert empty.json() == {"collections": []}

        denied = client.put("/api/listening/collections", json={"name": "雅思机经听力 Part2"})
        assert denied.status_code == 401

        token = register(client, "uploader")
        created = client.put(
            "/api/listening/collections",
            json={"name": "雅思机经听力 Part2"},
            headers=auth(token),
        )
        assert created.status_code == 200
        assert created.json()["name"] == "雅思机经听力 Part2"

        test = client.put(
            "/api/listening/tests",
            json={"collection": "雅思机经听力 Part2", "name": "Hampshire tour"},
            headers=auth(token),
        )
        assert test.status_code == 200
        test_id = test.json()["id"]

        uploaded = client.put(
            f"/api/listening/tests/{test_id}/file",
            params={"path": "Hampshire tour.srt"},
            content=b"1\n00:00:00,000 --> 00:00:01,000\nHello\n",
            headers=auth(token),
        )
        assert uploaded.status_code == 200
        extra = client.put(
            f"/api/listening/tests/{test_id}/file?path=notes.txt",
            content=b"extra",
            headers=auth(token),
        )
        assert extra.status_code == 200

        library = client.get("/api/listening/library")
        assert library.status_code == 200
        collections = library.json()["collections"]
        assert collections[0]["name"] == "雅思机经听力 Part2"
        assert collections[0]["tests"][0]["name"] == "Hampshire tour"
        paths = [item["path"] for item in collections[0]["tests"][0]["files"]]
        assert paths == ["Hampshire tour.srt", "notes.txt"]

        downloaded = client.get(
            f"/api/listening/tests/{test_id}/file",
            params={"path": "Hampshire tour.srt"},
        )
        assert downloaded.status_code == 200
        assert downloaded.content.startswith(b"1\n")

        kept = client.put(
            f"/api/listening/tests/{test_id}/files",
            json={"paths": ["Hampshire tour.srt"]},
            headers=auth(token),
        )
        assert kept.status_code == 200
        assert [item["path"] for item in kept.json()["files"]] == ["Hampshire tour.srt"]
        missing = client.get(f"/api/listening/tests/{test_id}/file?path=notes.txt")
        assert missing.status_code == 404


def test_listening_rejects_path_escape_and_oversize(tmp_path):
    with make_client(tmp_path) as client:
        token = register(client, "uploader")
        test = client.put(
            "/api/listening/tests",
            json={"collection": "Part2", "name": "Lesson"},
            headers=auth(token),
        )
        test_id = test.json()["id"]
        escaped = client.put(
            f"/api/listening/tests/{test_id}/file?path=../secret.txt",
            content=b"nope",
            headers=auth(token),
        )
        assert escaped.status_code == 400
        huge = client.put(
            f"/api/listening/tests/{test_id}/file?path=big.mp3",
            content=b"x" * (12 * 1024 * 1024 + 1),
            headers=auth(token),
        )
        assert huge.status_code == 400
