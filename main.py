# imports from flask
from datetime import datetime
from urllib.parse import urljoin, urlparse
from flask import abort, redirect, render_template, request, send_from_directory, url_for, jsonify, current_app, g # import render_template from "public" flask libraries
from flask_login import current_user, login_user, logout_user
from flask.cli import AppGroup
from flask_login import current_user, login_required
from flask import current_app
from dotenv import load_dotenv

# import "objects" from "this" project
from __init__ import app, db, login_manager, socketio  # Key Flask objects
# API endpoints
from api.authorize import throttled
from api.user import user_api 
from api.python_exec_api import python_exec_api
from api.javascript_exec_api import javascript_exec_api
from api.section import section_api
from api.persona_api import persona_api
from api.pfp import pfp_api
from api.analytics import analytics_api
from api.student import student_api
from api.groq_api import groq_api
from api.gemini_api import gemini_api
from api.microblog_api import microblog_api
from api.classroom_api import classroom_api
from api.data_export_import_api import data_export_import_api
from hacks.joke import joke_api  # Import the joke API blueprint
from api.post import post_api  # Import the social media post API
from api.otp_api import otp_api
from api.game_api import game_api
from api.game_social_api import game_social_api
from api.presence_api import presence_api
from api.friendship_api import friendship_api
from api.community_events import community_events
import api.multiplayer  # registers Socket.IO event handlers
#from api.announcement import announcement_api ##temporary revert

# database Initialization functions
from model import account_types, guest_window
from model.user import User, initUsers, ensure_admin, ensure_configured_accounts
from model.friendship import FriendRequest
from model.user import Section;
from model.github import GitHubUser
from model.feedback import Feedback
from api.analytics import get_date_range
# from api.grade_api import grade_api
from api.study import study_api
from api.feedback_api import feedback_api
from model.study import Study, initStudies
from model.classroom import Classroom
from model.persona import Persona, initPersonas, initPersonaUsers
from model.post import Post, init_posts
from model.game import Game
from model.game_score import GameScore
from model.game_comment import GameComment
from model.microblog import MicroBlog, Topic, initMicroblogs
from hacks.jokes import initJokes 
# from model.announcement import Announcement ##temporary revert

# server only Views

import os
import requests

# Load environment variables
load_dotenv()

app.config['KASM_SERVER'] = os.getenv('KASM_SERVER')
app.config['KASM_API_KEY'] = os.getenv('KASM_API_KEY')
app.config['KASM_API_KEY_SECRET'] = os.getenv('KASM_API_KEY_SECRET')



# register URIs for api endpoints
if os.environ.get('DEPLOYMENT_MODE', 'false').lower() != 'true':
    app.register_blueprint(python_exec_api)
    app.register_blueprint(javascript_exec_api)
app.register_blueprint(user_api)
app.register_blueprint(section_api)
app.register_blueprint(persona_api)
app.register_blueprint(pfp_api) 
app.register_blueprint(groq_api)
app.register_blueprint(gemini_api)
app.register_blueprint(microblog_api)

app.register_blueprint(analytics_api)
app.register_blueprint(student_api)
# app.register_blueprint(grade_api)
app.register_blueprint(study_api)
app.register_blueprint(classroom_api)
app.register_blueprint(feedback_api)
app.register_blueprint(data_export_import_api)  # Register the data export/import API
app.register_blueprint(joke_api)  # Register the joke API blueprint
app.register_blueprint(post_api)  # Register the social media post API
app.register_blueprint(otp_api)
app.register_blueprint(game_api)
app.register_blueprint(game_social_api)
from api.community import community
app.register_blueprint(community)
app.register_blueprint(presence_api)
app.register_blueprint(friendship_api)
app.register_blueprint(community_events)
from api.resources import resources_api, init_resources
app.register_blueprint(resources_api)
# app.register_blueprint(announcement_api) ##temporary revert

# Startup initialization — create tables and seed default data on first run
with app.app_context():
    # Never discard saved games as a side effect of starting the server.
    from sqlalchemy import inspect, text
    _inspector = inspect(db.engine)
    if 'games' in _inspector.get_table_names():
        _cols = [c['name'] for c in _inspector.get_columns('games')]
        if 'name' not in _cols:
            raise RuntimeError(
                "Legacy games schema detected. Back up the database and migrate it "
                "before starting this version; no saved games have been deleted."
            )
    if _inspector.has_table('uesl_event') and 'description' not in {c['name'] for c in _inspector.get_columns('uesl_event')}:
        with db.engine.begin() as connection:
            connection.execute(text("ALTER TABLE uesl_event ADD COLUMN description TEXT"))
            connection.execute(text("UPDATE uesl_event SET description='' WHERE description IS NULL"))
    if _inspector.has_table('uesl_event_comment') and 'edited' not in {c['name'] for c in _inspector.get_columns('uesl_event_comment')}:
        with db.engine.begin() as connection:
            connection.execute(text("ALTER TABLE uesl_event_comment ADD COLUMN edited BOOLEAN NOT NULL DEFAULT FALSE"))
    if _inspector.has_table('users'):
        columns = {col['name'] for col in _inspector.get_columns('users')}
        with db.engine.begin() as connection:
            if 'token_version' not in columns:
                connection.execute(text('ALTER TABLE users ADD COLUMN token_version INTEGER NOT NULL DEFAULT 0'))
            if 'active' not in columns:
                connection.execute(text('ALTER TABLE users ADD COLUMN active BOOLEAN NOT NULL DEFAULT TRUE'))
            if 'last_verified' not in columns:
                connection.execute(text('ALTER TABLE users ADD COLUMN last_verified DATETIME'))
    db.create_all()   # creates any missing tables (including new games schema)
    if User.query.count() == 0:
        initUsers()   # only seed on first run — avoids duplicate/integrity errors on restart
    ensure_configured_accounts()
    from model.gamemaker_personas import init_gamemaker_personas
    init_gamemaker_personas()
    initJokes()
    init_resources()  # starter coding resources, added once when the table is empty
    ensure_admin()    # guarantee admin superuser exists with dev mode on


@app.get('/api/health')
def health():
    """Confirm that the API and its configured database are reachable."""
    db.session.execute(text('SELECT 1'))
    return jsonify(status='ok', service='gamemaker-backend')

# Tell Flask-Login the view function name of your login route
login_manager.login_view = "login"

@login_manager.unauthorized_handler
def unauthorized_callback():
    return redirect(url_for('login', next=request.path))

# register URIs for server pages
@login_manager.user_loader
def load_user(user_id):
    identifier, _, version = user_id.partition(':')
    if not identifier.isdecimal():
        return None
    user = db.session.get(User, int(identifier))
    if user and user.is_active and str(user.token_version or 0) == (version or "0"):
        return user
    return None

@app.before_request
def limit_session_accounts():
    """An account type limited to a list of requests (a guest), and to a number of them a minute,
    is held to that on Flask's own pages and login session too, not only through the API's token
    check."""
    if request.endpoint == 'static' or request.method == 'OPTIONS' or not current_user.is_authenticated:
        return None
    if not account_types.request_allowed(current_user.role, request.method, request.path):
        return jsonify({'message': 'This type of account is not allowed to do that.'}), 403
    if throttled(current_user):
        return jsonify({'message': 'Too many requests. Wait a minute.'}), 429, {'Retry-After': '60'}
    return None

@app.context_processor
def inject_user():
    return dict(current_user=current_user)

# Helper function to check if the URL is safe for redirects
def is_safe_url(target):
    ref_url = urlparse(request.host_url)
    test_url = urlparse(urljoin(request.host_url, target))
    return test_url.scheme in ('http', 'https') and ref_url.netloc == test_url.netloc

@app.route('/login', methods=['GET', 'POST'])
def login():
    error = None
    next_page = request.args.get('next', '') or request.form.get('next', '')
    if request.method == 'POST':
        user = User.query.filter_by(_uid=request.form['username']).first()
        if user and user.is_active and user.is_password(request.form['password']):
            login_user(user)
            if not is_safe_url(next_page):
                return abort(400)
            return redirect(next_page or url_for('index'))
        else:
            error = 'Invalid username or password.'
    return render_template("login.html", error=error, next=next_page)


@app.route('/google-login', methods=['POST'])
def google_login():
    credential = request.form.get('credential', '')
    next_page = request.form.get('next', '')
    if not credential:
        return render_template("login.html", error='Google sign-in failed. Please try again.', next=next_page)
    try:
        from google.oauth2 import id_token
        from google.auth.transport import requests as grequests
        GOOGLE_CLIENT_ID = '714327350398-q7jtd45cknoa0ijsgsg0d0iedk7epqdo.apps.googleusercontent.com'
        info = id_token.verify_oauth2_token(credential, grequests.Request(), GOOGLE_CLIENT_ID)
        email = info.get('email', '').strip().lower()
    except Exception:
        return render_template("login.html", error='Invalid Google credential. Please try again.', next=next_page)
    user = User.query.filter_by(_email=email, _auth_type='google').first()
    if not user or not user.is_active:
        return render_template("login.html", error=f'No account found for {email}. Please sign up first.', next=next_page)
    login_user(user)
    if next_page and not is_safe_url(next_page):
        return abort(400)
    return redirect(next_page or url_for('index'))

@app.route('/studytracker')  # route for the study tracker page
def studytracker():
    return render_template("studytracker.html")
    
@app.route('/logout')
def logout():
    logout_user()
    return redirect(url_for('index'))

@app.errorhandler(404)  # catch for URL not found
def page_not_found(e):
    # note that we set the 404 status explicitly
    return render_template('404.html'), 404

@app.route('/')  # connects default URL to index() function
def index():
    return render_template("index.html")



@app.route('/users/table2')
@login_required
def u2table():
    users = User.query.all() if current_user.is_staff() else [current_user]
    window_closes = guest_window.closes_at()
    return render_template("u2table.html", user_data=users, role_options=current_user.grantable_roles(),
                           guest_window_closes=None if window_closes is None else window_closes.isoformat() + "Z",
                           staff_account_types=account_types.staff_created(), guest_window_max=account_types.window_max_minutes())

@app.route('/sections/')
@login_required
def sections():
    sections = Section.query.all()
    return render_template("sections.html", sections=sections)

@app.route('/persona/')
@login_required
def persona():
    personas = Persona.query.all()
    return render_template("persona.html", personas=personas)

# Helper function to extract uploads for a user (ie PFP image)
@app.route('/uploads/<path:filename>')
def uploaded_file(filename):
    return send_from_directory(current_app.config['UPLOAD_FOLDER'], filename)
 
@app.route('/users/delete/<int:user_id>', methods=['DELETE'])
@login_required
def delete_user(user_id):
    user = User.query.get(user_id)
    if user:
        blocker = user.deletion_blocker(current_user)
        if blocker:
            return jsonify(error=blocker[1]), blocker[0]
        if not user.delete():
            return jsonify(error="Account still has linked records"), 409
        return jsonify({'message': 'User deleted successfully'}), 200
    return jsonify({'error': 'User not found'}), 404

@app.route('/users/reset_password/<int:user_id>', methods=['POST'])
@login_required
def reset_password(user_id):
    if current_user.role != 'Admin':
        return jsonify({'error': 'Unauthorized'}), 403
    
    user = User.query.get(user_id)
    if not user:
        return jsonify({'error': 'User not found'}), 404

    # Set the new password
    if user.update({"password": app.config['DEFAULT_PASSWORD']}):
        return jsonify({'message': 'Password reset successfully'}), 200
    return jsonify({'error': 'Password reset failed'}), 500

@app.route('/kasm_users')
@login_required
def kasm_users():
    if not current_user.is_admin():
        abort(403)
    # Fetch configuration details from environment or app config
    SERVER = current_app.config.get('KASM_SERVER')
    API_KEY = current_app.config.get('KASM_API_KEY')
    API_KEY_SECRET = current_app.config.get('KASM_API_KEY_SECRET')

    # Validate required configurations
    if not SERVER or not API_KEY or not API_KEY_SECRET:
        return render_template('error.html', message='KASM keys are missing'), 400

    try:
        # Prepare API request details
        url = f"{SERVER}/api/public/get_users"
        data = {
            "api_key": API_KEY,
            "api_key_secret": API_KEY_SECRET
        }

        # Perform the POST request
        response = requests.post(url, json=data, timeout=10)  # Added timeout for reliability

        # Validate the API response
        if response.status_code != 200:
            return render_template(
                'error.html', 
                message='Failed to get users', 
                code=response.status_code
            ), response.status_code

        # Parse the users list from the response
        users = response.json().get('users', [])

        # Process `last_session` and handle potential parsing issues
        for user in users:
            last_session = user.get('last_session')
            try:
                user['last_session'] = datetime.fromisoformat(last_session) if last_session else None
            except ValueError:
                user['last_session'] = None  # Fallback for invalid date formats

        # Sort users by `last_session`, treating `None` as the oldest date
        sorted_users = sorted(
            users, 
            key=lambda x: x['last_session'] or datetime.min, 
            reverse=True
        )

        # Render the sorted users in the template
        return render_template('kasm_users.html', users=sorted_users)

    except requests.RequestException as e:
        # Handle connection errors or other request exceptions
        return render_template(
            'error.html', 
            message=f"Error connecting to KASM API: {str(e)}"
        ), 500
        
        
@app.route('/delete_user/<user_id>', methods=['DELETE'])
@login_required
def delete_user_kasm(user_id):
    if current_user.role != 'Admin':
        return jsonify({'error': 'Unauthorized'}), 403
    
    SERVER = current_app.config.get('KASM_SERVER')
    API_KEY = current_app.config.get('KASM_API_KEY')
    API_KEY_SECRET = current_app.config.get('KASM_API_KEY_SECRET')

    if not SERVER or not API_KEY or not API_KEY_SECRET:
        return {'message': 'KASM keys are missing'}, 400

    try:
        # Kasm API to delete a user
        url = f"{SERVER}/api/public/delete_user"
        data = {
            "api_key": API_KEY,
            "api_key_secret": API_KEY_SECRET,
            "target_user": {"user_id": user_id},
            "force": False
        }
        response = requests.post(url, json=data)

        if response.status_code == 200:
            return {'message': 'User deleted successfully'}, 200
        else:
            return {'message': 'Failed to delete user'}, response.status_code

    except requests.RequestException as e:
        return {'message': 'Error connecting to KASM API', 'error': str(e)}, 500


@app.route('/update_user/<string:uid>', methods=['PUT'])
@login_required
def update_user(uid):
    # Authorization check
    if not current_user.is_admin():
        return jsonify({'error': 'Unauthorized'}), 403

    user = User.query.filter_by(_uid=uid).first_or_404()
    data = request.get_json()
    if not isinstance(data, dict) or not data or data.keys() - {'name', 'email', 'password', 'kasm_server_needed'}:
        return jsonify(error='Supply a name, email or password'), 400
    if not all((isinstance(value, bool) if key == "kasm_server_needed" else isinstance(value, str) and value.strip()) for key, value in data.items()):
        return jsonify(error='Fields cannot be empty'), 400
    if not user.update(data):
        return jsonify(error='Account could not be updated'), 409
    return jsonify(message='Account updated')


# Create an AppGroup for custom commands
custom_cli = AppGroup('custom', help='Custom commands')

# Define a command to run the data generation functions
@custom_cli.command('generate_data')
def generate_data():
    initUsers()
    initMicroblogs()
    initPersonas()
    initPersonaUsers()

# Register the custom command group with the Flask application
app.cli.add_command(custom_cli)
        
# this runs the flask application on the development server
if __name__ == "__main__":
    host = os.environ.get('FLASK_HOST', '127.0.0.1')
    port = app.config['FLASK_PORT']
    print(f"** Server running: http://localhost:{port}")
    debug = os.environ.get('FLASK_DEBUG', 'false').lower() == 'true'
    socketio.run(app, debug=debug, host=host, port=port, use_reloader=False, allow_unsafe_werkzeug=True)
