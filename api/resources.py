"""Coding resources for people with disabilities. Anyone can read them; only Admins can change them."""
from urllib.parse import urlparse

from flask import Blueprint, abort, current_app, jsonify, request
from werkzeug.exceptions import HTTPException

from __init__ import db
from api.authorize import token_required

resources_api = Blueprint("resources_api", __name__, url_prefix="/api/resources")
admin_only = token_required(["Admin"])


class ResourceCategory(db.Model):
    __tablename__ = "uesl_resource_category"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False, unique=True)
    description = db.Column(db.String(400), nullable=False, default="")
    icon = db.Column(db.String(16), nullable=False, default="")
    position = db.Column(db.Integer, nullable=False, default=0)
    items = db.relationship("Resource", backref="category", cascade="all, delete-orphan",
                            order_by="Resource.position, Resource.id")


class Resource(db.Model):
    __tablename__ = "uesl_resource"
    id = db.Column(db.Integer, primary_key=True)
    category_id = db.Column(db.ForeignKey("uesl_resource_category.id"), nullable=False, index=True)
    title = db.Column(db.String(160), nullable=False)
    url = db.Column(db.String(500), nullable=False)
    description = db.Column(db.String(400), nullable=False, default="")
    position = db.Column(db.Integer, nullable=False, default=0)


@resources_api.before_request
def check_browser_origin():
    origin = request.headers.get("Origin")
    if request.method in ("POST", "PUT", "PATCH", "DELETE") and origin:
        if origin != request.host_url.rstrip("/") and origin not in current_app.config["COMMUNITY_ORIGINS"]:
            abort(403, "Origin is not allowed to change UESL resources.")


@resources_api.errorhandler(HTTPException)
def error(exc):
    return jsonify(message=exc.description), exc.code


def text(data, key, limit, required=True):
    value = data.get(key, "")
    if value is None:
        value = ""
    if not isinstance(value, str) or len(value.strip()) > limit or (required and not value.strip()):
        label = key.replace("_", " ")
        abort(400, f"Enter the {label} ({'1' if required else '0'} to {limit} characters).")
    return value.strip()


def link(data):
    url = text(data, "url", 500)
    if url.startswith("/") and not url.startswith("//"):
        return url  # A page on this site, such as /play/.
    parts = urlparse(url)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        abort(400, "Enter a web address that starts with https://, or a page on this site such as /play/.")
    return url


def body():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        abort(400, "Expected an object.")
    return data


def listing():
    categories = ResourceCategory.query.order_by(ResourceCategory.position, ResourceCategory.id).all()
    return [{
        "id": category.id, "category": category.name, "description": category.description, "icon": category.icon,
        "items": [{"id": item.id, "title": item.title, "url": item.url, "description": item.description}
                  for item in category.items],
    } for category in categories]


def category_named(name, description="", icon=""):
    category = ResourceCategory.query.filter(db.func.lower(ResourceCategory.name) == name.lower()).first()
    if category:
        return category
    last = db.session.query(db.func.max(ResourceCategory.position)).scalar()
    category = ResourceCategory(name=name, description=description, icon=icon, position=(last or 0) + 1)
    db.session.add(category)
    db.session.flush()
    return category


def next_position(category):
    return max((item.position for item in category.items), default=0) + 1


@resources_api.get("")
def read_resources():
    return jsonify(listing())


@resources_api.get("/access")
@admin_only
def access():
    return jsonify(admin=True)


@resources_api.post("")
@admin_only
def add_resource():
    data = body()
    category = category_named(text(data, "category", 120), text(data, "category_description", 400, False),
                              text(data, "icon", 16, False))
    category.items.append(Resource(title=text(data, "title", 160), url=link(data),
                                   description=text(data, "description", 400, False),
                                   position=next_position(category)))
    db.session.commit()
    return jsonify(listing()), 201


@resources_api.put("/<int:resource_id>")
@admin_only
def edit_resource(resource_id):
    item = db.get_or_404(Resource, resource_id)
    data = body()
    item.title = text(data, "title", 160)
    item.url = link(data)
    item.description = text(data, "description", 400, False)
    if "category" in data:
        category = category_named(text(data, "category", 120))
        if category.id != item.category_id:
            item.category = category
            item.position = next_position(category)
    db.session.commit()
    return jsonify(listing())


@resources_api.delete("/<int:resource_id>")
@admin_only
def delete_resource(resource_id):
    db.session.delete(db.get_or_404(Resource, resource_id))
    db.session.commit()
    return jsonify(listing())


@resources_api.put("/categories/<int:category_id>")
@admin_only
def edit_category(category_id):
    category = db.get_or_404(ResourceCategory, category_id)
    data = body()
    name = text(data, "category", 120)
    clash = ResourceCategory.query.filter(db.func.lower(ResourceCategory.name) == name.lower(),
                                          ResourceCategory.id != category.id).first()
    if clash:
        abort(409, "Another category already has that name.")
    category.name = name
    category.description = text(data, "description", 400, False)
    category.icon = text(data, "icon", 16, False)
    db.session.commit()
    return jsonify(listing())


@resources_api.put("/categories/<int:category_id>/move")
@admin_only
def move_category(category_id):
    direction = body().get("direction")
    if direction not in ("up", "down"):
        abort(400, "Choose up or down.")
    categories = ResourceCategory.query.order_by(ResourceCategory.position, ResourceCategory.id).all()
    index = next((i for i, category in enumerate(categories) if category.id == category_id), None)
    if index is None:
        abort(404, "That category no longer exists.")
    other = index - 1 if direction == "up" else index + 1
    if 0 <= other < len(categories):
        categories[index], categories[other] = categories[other], categories[index]
        for position, category in enumerate(categories, start=1):
            category.position = position
        db.session.commit()
    return jsonify(listing())


@resources_api.delete("/categories/<int:category_id>")
@admin_only
def delete_category(category_id):
    db.session.delete(db.get_or_404(ResourceCategory, category_id))
    db.session.commit()
    return jsonify(listing())


STARTER_RESOURCES = [
    ("Start with blocks", "🧩", "Drag and drop code blocks. Very little reading or typing.", [
        ("Scratch", "https://scratch.mit.edu/", "Make stories, games and animations by snapping blocks together."),
        ("ScratchJr", "https://www.scratchjr.org/", "A simpler Scratch for tablets that uses pictures instead of words."),
        ("Blockly Games", "https://blockly.games/", "Short puzzle games that teach coding one step at a time."),
        ("Code.org courses", "https://code.org/", "Free lessons with videos, and puzzles you can do at your own pace."),
    ]),
    ("Make your own games", "🎮", "Build a game you can play with friends.", [
        ("UESL Game Maker", "/play/", "Our own game builder. Change a level, press play and see it work."),
        ("MakeCode Arcade", "https://arcade.makecode.com/", "Build retro arcade games with blocks or text, and play them in the browser."),
        ("GDevelop", "https://gdevelop.io/", "Make 2D games with events instead of typing code."),
        ("Minecraft Education", "https://education.minecraft.net/", "Code inside Minecraft with blocks or Python."),
    ]),
    ("Coding with a screen reader or low vision", "🔊", "Tools made to work with speech, braille and magnification.", [
        ("Quorum", "https://quorumlanguage.com/", "A programming language designed to work well with screen readers."),
        ("Code Jumper", "https://www.aph.org/product/code-jumper/", "A hands-on coding kit you build with your hands, made for blind and low-vision learners."),
        ("NVDA screen reader", "https://www.nvaccess.org/", "A free screen reader for Windows that many blind programmers use."),
        ("VS Code accessibility", "https://code.visualstudio.com/docs/configure/accessibility/accessibility",
         "How to use the VS Code editor with a screen reader, zoom and keyboard only."),
        ("Swift Playgrounds", "https://www.apple.com/swift/playgrounds/", "Learn to code on iPad or Mac, and it works with VoiceOver."),
    ]),
    ("Learn at your own pace", "🐢", "Videos and lessons you can pause, repeat and come back to.", [
        ("Khan Academy computing", "https://www.khanacademy.org/computing", "Short videos and practice for coding and computer science."),
        ("Hour of Code", "https://hourofcode.com/", "One-hour coding activities to try, including many without reading."),
        ("Teachable Machine", "https://teachablemachine.withgoogle.com/", "Teach a computer to recognize pictures or sounds without writing code."),
        ("freeCodeCamp", "https://www.freecodecamp.org/", "Free step-by-step lessons for building websites."),
    ]),
    ("Help with reading and focus", "📖", "Settings and tools that make text easier to read.", [
        ("UESL accessibility settings", "/profile", "Change text size and colors, and turn on read-aloud for this site."),
        ("OpenDyslexic font", "https://opendyslexic.org/", "A free font that some people with dyslexia find easier to read."),
        ("VoiceOver on Mac", "https://support.apple.com/guide/voiceover/welcome/mac", "Apple's guide to the built-in Mac screen reader."),
        ("Apple accessibility features", "https://www.apple.com/accessibility/", "Built-in tools on iPhone, iPad and Mac for vision, hearing, movement and learning."),
    ]),
    ("Programs and support", "🤝", "Groups that help people with disabilities learn computing.", [
        ("AccessComputing", "https://www.washington.edu/accesscomputing/",
         "University of Washington program that helps students with disabilities succeed in computing."),
        ("DO-IT", "https://www.washington.edu/doit/", "Programs, mentoring and guides for students with disabilities."),
        ("AccessCSforAll", "https://www.washington.edu/accesscomputing/accesscsforall",
         "Coding tools and lessons that work for students with disabilities."),
        ("Code.org accessibility", "https://code.org/accessibility", "How Code.org lessons work with assistive technology."),
    ]),
    ("For families and teachers", "🧑‍🏫", "Guides for helping someone you support learn to code.", [
        ("How people with disabilities use the web", "https://www.w3.org/WAI/people-use-web/",
         "Short stories that show how different people use computers."),
        ("Making content usable for cognitive disabilities", "https://www.w3.org/TR/coga-usable/",
         "W3C guidance for making apps clear for people with learning and cognitive disabilities."),
        ("Bootstrap", "https://www.bootstrapworld.org/", "Free coding lessons that connect to math, with accessible versions."),
    ]),
]


def init_resources():
    """Add the starter resources once, when the table is empty."""
    if ResourceCategory.query.first():
        return
    for position, (name, icon, description, items) in enumerate(STARTER_RESOURCES, start=1):
        category = ResourceCategory(name=name, icon=icon, description=description, position=position)
        category.items = [Resource(title=title, url=url, description=about, position=index)
                          for index, (title, url, about) in enumerate(items, start=1)]
        db.session.add(category)
    db.session.commit()
