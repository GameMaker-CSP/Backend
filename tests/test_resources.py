"""Anyone can read coding resources; only Admin accounts can add, edit, reorder or remove them."""
import os
import subprocess
import sys
import unittest
from pathlib import Path


class Resources(unittest.TestCase):
    def test_workflow(self):
        # Flask-SQLAlchemy reads DATABASE_URL at import time, so run in a child with its own database.
        subprocess.run([sys.executable, __file__, "--isolated"],
                       cwd=Path(__file__).resolve().parents[1],
                       env={**os.environ, "DATABASE_URL": "sqlite:///:memory:"}, check=True)


def run_isolated():
    import jwt
    from __init__ import app, db, login_manager
    from api.resources import init_resources, resources_api, STARTER_RESOURCES
    from model import persona  # Registers User's existing many-to-many table.
    from model.user import User

    app.config.update(TESTING=True, SECRET_KEY="isolated-testing-secret-only-not-for-deployment")
    app.register_blueprint(resources_api)
    login_manager.user_loader(lambda user_id: db.session.get(User, int(user_id)))
    with app.app_context():
        db.create_all()
        for name, uid, role in (("Test Admin", "admin1", "Admin"), ("Test Teacher", "teacher1", "Teacher"),
                                ("Test Member", "member1", "User")):
            db.session.add(User(name, uid, role=role, totp_enabled=False))
        db.session.commit()
        init_resources()
        init_resources()  # Running twice must not duplicate the starter list.

    def client(uid=None):
        result = app.test_client()
        if uid:
            token = jwt.encode({"_uid": uid}, app.config["SECRET_KEY"], algorithm="HS256")
            result.set_cookie(app.config["JWT_TOKEN_NAME"], token)
        return result

    admin, teacher, member, guest = [client(uid) for uid in ("admin1", "teacher1", "member1", None)]
    headers = {"X-Origin": "client"}

    listing = guest.get("/api/resources").get_json()
    assert [c["category"] for c in listing] == [c[0] for c in STARTER_RESOURCES]
    assert sum(len(c["items"]) for c in listing) == sum(len(c[3]) for c in STARTER_RESOURCES)

    # Only Admins see the editing tools or can change anything.
    assert guest.get("/api/resources/access").status_code == 401
    assert member.get("/api/resources/access").status_code == 403
    assert teacher.get("/api/resources/access").status_code == 403
    assert admin.get("/api/resources/access").get_json() == {"admin": True}
    new = {"category": "Start with blocks", "title": "Snap!", "url": "https://snap.berkeley.edu/",
           "description": "Blocks for older learners."}
    for user in (guest, member, teacher):
        assert user.post("/api/resources", headers=headers, json=new).status_code in (401, 403)
    first = listing[0]["items"][0]["id"]
    assert member.delete(f"/api/resources/{first}", headers=headers).status_code == 403
    assert teacher.put(f"/api/resources/categories/{listing[0]['id']}", headers=headers,
                       json={"category": "Hacked"}).status_code == 403

    # Adding to an existing category matches its name without caring about capital letters.
    response = admin.post("/api/resources", headers=headers, json={**new, "category": "start WITH blocks"})
    assert response.status_code == 201, response.get_json()
    blocks = response.get_json()[0]
    assert blocks["items"][-1]["title"] == "Snap!" and len(response.get_json()) == len(STARTER_RESOURCES)

    # A new category goes at the end.
    response = admin.post("/api/resources", headers=headers, json={
        "category": "Local classes", "category_description": "Coding classes near San Diego.",
        "icon": "📍", "title": "UESL Game Maker", "url": "/play/"})
    assert response.status_code == 201
    assert response.get_json()[-1]["category"] == "Local classes"

    # Bad input is rejected with a plain message.
    for bad in ({**new, "url": "javascript:alert(1)"}, {**new, "url": "//evil.example"}, {**new, "title": " "},
                {**new, "category": ""}, {**new, "title": "x" * 161}):
        response = admin.post("/api/resources", headers=headers, json=bad)
        assert response.status_code == 400 and response.get_json()["message"], bad

    # Edit an item and move it to another category.
    snap = blocks["items"][-1]["id"]
    response = admin.put(f"/api/resources/{snap}", headers=headers, json={
        "title": "Snap! (Berkeley)", "url": "https://snap.berkeley.edu/", "description": "", "category": "Local classes"})
    assert response.status_code == 200
    moved = {i["title"]: c["category"] for c in response.get_json() for i in c["items"]}
    assert moved["Snap! (Berkeley)"] == "Local classes"

    # Reorder, rename and remove categories.
    local = response.get_json()[-1]["id"]
    order = admin.put(f"/api/resources/categories/{local}/move", headers=headers, json={"direction": "up"}).get_json()
    assert order[-2]["category"] == "Local classes"
    assert admin.put(f"/api/resources/categories/{local}", headers=headers,
                     json={"category": "Start with blocks"}).status_code == 409
    renamed = admin.put(f"/api/resources/categories/{local}", headers=headers,
                        json={"category": "Classes near you", "description": "", "icon": ""}).get_json()
    assert any(c["category"] == "Classes near you" for c in renamed)
    assert admin.delete(f"/api/resources/{first}", headers=headers).status_code == 200
    remaining = admin.delete(f"/api/resources/categories/{local}", headers=headers).get_json()
    assert all(c["category"] != "Classes near you" for c in remaining)
    assert admin.delete("/api/resources/999999", headers=headers).status_code == 404

    # A page on a site that isn't allowed can't make changes, even for an Admin.
    assert admin.post("/api/resources", headers={**headers, "Origin": "https://evil.example"},
                      json=new).status_code == 403
    print("resources workflow passed")


if __name__ == "__main__" and "--isolated" in sys.argv:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    run_isolated()
elif __name__ == "__main__":
    unittest.main()
