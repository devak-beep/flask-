from flask import Flask, render_template, request as flask_request, redirect, url_for, jsonify
from datetime import datetime
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import or_, text

# Serve the existing `Static/` directory (note: Linux is case-sensitive)
app = Flask(__name__, static_folder='Static', static_url_path='/Static')
app.config['SQLALCHEMY_DATABASE_URI'] = "sqlite:///todo.db"
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
db = SQLAlchemy(app)


class Todo(db.Model):
    sno = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(200), nullable=False)
    description = db.Column(db.String(500), nullable=False)
    date_created = db.Column(db.DateTime, default=datetime.utcnow)
    # explicit ordering column (separate from primary key)
    position = db.Column(db.Integer, nullable=False, default=0)

    def __repr__(self) -> str:
        return f"{self.sno} - {self.title}"


# --- Create all tables on app startup (for Render/gunicorn compatibility) ---
with app.app_context():
    db.create_all()


# --- Migration: ensure `position` column exists and is populated ---
def ensure_position_column():
    # use PRAGMA table_info to reliably detect columns in SQLite
    table_name = Todo.__table__.name
    with db.engine.connect() as conn:
        res = conn.execute(text(f"PRAGMA table_info('{table_name}')")).fetchall()
        cols = [r[1] for r in res]
        if 'position' not in cols:
            conn.execute(text(f'ALTER TABLE {table_name} ADD COLUMN position INTEGER DEFAULT 0'))
            conn.commit()

    # populate position for rows where position is null/0 or not sequential
    todos = Todo.query.order_by(Todo.date_created.asc()).all()
    need_update = False
    for idx, t in enumerate(todos, start=1):
        if t.position != idx:
            t.position = idx
            need_update = True
    if need_update:
        db.session.commit()

# run migration at startup (safe-guarded)
with app.app_context():
    try:
        ensure_position_column()
    except Exception:
        import traceback
        traceback.print_exc()


@app.after_request
def add_no_cache_headers(response):
    """Disable caching for all responses to see updates immediately."""
    response.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
    response.headers['Pragma'] = 'no-cache'
    response.headers['Expires'] = '0'
    return response

@app.route("/", methods=['GET', 'POST'])
def hello_world():
    # Show all todos and handle new todo submission
    if flask_request.method == 'POST':
        title = flask_request.form.get('title')
        description = flask_request.form.get('description')
        if title and description:
            # set position to max position + 1 so new todos append at the end
            max_pos = db.session.query(db.func.max(Todo.position)).scalar() or 0
            todo = Todo(title=title, description=description, position=max_pos + 1)
            db.session.add(todo)
            db.session.commit()
    # Search support (GET param `q`)
    q = flask_request.args.get('q', '').strip()
    if q:
        # case-insensitive search in title or description
        todos = Todo.query.filter(
            or_(Todo.title.ilike(f"%{q}%"), Todo.description.ilike(f"%{q}%"))
        ).order_by(Todo.position.asc()).all()
    else:
        todos = Todo.query.order_by(Todo.position.asc()).all()
    return render_template("Index.html", todos=todos)


@app.route('/delete/<int:sno>', methods=['POST'])
def delete_todo(sno: int):
    todo = Todo.query.get_or_404(sno)
    db.session.delete(todo)
    db.session.commit()
    
    # Rebuild the positions: reassign position values to remaining todos in order
    todos = Todo.query.order_by(Todo.position.asc()).all()
    for index, todo_item in enumerate(todos, start=1):
        todo_item.position = index
    db.session.commit()
    
    return redirect(url_for('hello_world'))


@app.route('/update/<int:sno>', methods=['POST'])
def update_todo(sno: int):
    todo = Todo.query.get_or_404(sno)
    title = flask_request.form.get('title')
    description = flask_request.form.get('description')
    if title and description:
        todo.title = title
        todo.description = description
        db.session.commit()
    return redirect(url_for('hello_world'))


@app.route('/reorder', methods=['POST'])
def reorder():
    data = flask_request.get_json() or {}
    order = data.get('order')
    if not isinstance(order, list):
        return jsonify({'error': 'invalid order'}), 400
    # Build a full new ordering: requested order first, then any remaining todos
    all_todos = Todo.query.order_by(Todo.position.asc()).all()
    current = {t.sno: t for t in all_todos}
    incoming = []
    for s in order:
        try:
            val = int(s)
        except Exception:
            continue
        if val in current and val not in incoming:
            incoming.append(val)
    remaining = [t.sno for t in all_todos if t.sno not in incoming]
    full_order = incoming + remaining

    if not full_order:
        return jsonify({'error': 'no valid todo ids provided'}), 400

    # Two-pass renumbering to avoid UNIQUE constraint collisions:
    # 1) assign temporary sno values that are > current max (offset)
    # 2) commit, then assign final sequential sno values
    max_sno = max((t.sno for t in all_todos), default=0)
    offset = max_sno + len(full_order) + 5

    # First pass: set temporary sno and update position
    for idx, sno in enumerate(full_order, start=1):
        todo = current[sno]
        todo.position = idx
        todo.sno = idx + offset
    db.session.commit()

    # Second pass: set final sno values based on position ordering
    todos_by_pos = Todo.query.order_by(Todo.position.asc()).all()
    for idx, todo in enumerate(todos_by_pos, start=1):
        todo.sno = idx
    db.session.commit()

    return jsonify({'success': True})

@app.route("/products")
def products():
    return "<p>This is products page</p>"

if __name__ == "__main__":
    app.run(debug=True , port=8000)