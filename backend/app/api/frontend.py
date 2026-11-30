from flask import Blueprint, send_from_directory, render_template_string
import os

frontend_bp = Blueprint('frontend', __name__)

# Serve static HTML for all non-API routes (SPA fallback)
@frontend_bp.route('/', defaults={'path': ''})
@frontend_bp.route('/<path:path>')
def catch_all(path):
    static_dir = os.path.join(os.path.dirname(__file__), '..', '..', '..', 'frontend', 'templates')
    index_path = os.path.join(static_dir, 'index.html')
    if os.path.exists(index_path):
        with open(index_path, 'r', encoding='utf-8') as f:
            return f.read(), 200, {'Content-Type': 'text/html'}
    return '<h1>YonderX Frontend not found</h1>', 404
