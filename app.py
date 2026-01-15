"""
PDFer - PDF Documentation Application
A Flask-based tool for accountants and technicians to manage PDF files.
"""

import os
import io
import zipfile
from datetime import datetime
from flask import Flask, render_template, request, send_file, jsonify, flash, redirect, url_for, session
from werkzeug.utils import secure_filename
from PyPDF2 import PdfMerger, PdfReader, PdfWriter
from PIL import Image

app = Flask(__name__)
app.secret_key = 'pdfer-secret-key-change-in-production'

# Configuration
UPLOAD_FOLDER = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'uploads')
OUTPUT_FOLDER = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'output')
DEFAULT_MAX_FILE_SIZE = 50 * 1024 * 1024  # 50MB default

# Allowed extensions
ALLOWED_PDF = {'pdf'}
ALLOWED_IMAGES = {'png', 'jpg', 'jpeg', 'bmp', 'gif', 'webp', 'tiff'}

# Ensure directories exist
os.makedirs(UPLOAD_FOLDER, exist_ok=True)
os.makedirs(OUTPUT_FOLDER, exist_ok=True)


def allowed_file(filename, allowed_extensions):
    """Check if file extension is allowed."""
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in allowed_extensions


def get_file_size_limit():
    """Get current file size limit from session or default."""
    return session.get('max_file_size', DEFAULT_MAX_FILE_SIZE)


def format_file_size(size_bytes):
    """Format file size in human-readable format."""
    for unit in ['B', 'KB', 'MB', 'GB']:
        if size_bytes < 1024.0:
            return f"{size_bytes:.2f} {unit}"
        size_bytes /= 1024.0
    return f"{size_bytes:.2f} TB"


def get_file_info(filepath):
    """Get file information."""
    stat = os.stat(filepath)
    return {
        'name': os.path.basename(filepath),
        'path': filepath,
        'size': stat.st_size,
        'size_formatted': format_file_size(stat.st_size),
        'modified': datetime.fromtimestamp(stat.st_mtime).strftime('%Y-%m-%d %H:%M'),
        'type': 'pdf' if filepath.lower().endswith('.pdf') else 'image'
    }


# ============== ROUTES ==============

@app.route('/')
def index():
    """Dashboard home page."""
    return render_template('index.html')


@app.route('/files')
def files():
    """File browser page."""
    file_list = []
    
    # Get files from uploads folder
    for filename in os.listdir(UPLOAD_FOLDER):
        filepath = os.path.join(UPLOAD_FOLDER, filename)
        if os.path.isfile(filepath):
            file_list.append(get_file_info(filepath))
    
    # Get files from output folder
    for filename in os.listdir(OUTPUT_FOLDER):
        filepath = os.path.join(OUTPUT_FOLDER, filename)
        if os.path.isfile(filepath):
            info = get_file_info(filepath)
            info['is_output'] = True
            file_list.append(info)
    
    # Sort by modification date (newest first)
    file_list.sort(key=lambda x: x['modified'], reverse=True)
    
    return render_template('files.html', files=file_list, max_size=format_file_size(get_file_size_limit()))


@app.route('/merge')
def merge():
    """PDF merge page."""
    return render_template('merge.html')


@app.route('/convert')
def convert():
    """Image to PDF converter page."""
    return render_template('convert.html')


@app.route('/compress')
def compress():
    """PDF compression page."""
    return render_template('compress.html')


@app.route('/settings')
def settings():
    """Settings page."""
    current_limit = get_file_size_limit() / (1024 * 1024)  # Convert to MB
    return render_template('settings.html', current_limit=current_limit)


# ============== API ENDPOINTS ==============

@app.route('/api/settings', methods=['POST'])
def update_settings():
    """Update application settings."""
    try:
        data = request.get_json()
        max_size_mb = float(data.get('max_file_size', 50))
        session['max_file_size'] = int(max_size_mb * 1024 * 1024)
        return jsonify({'success': True, 'message': f'File size limit set to {max_size_mb} MB'})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 400


@app.route('/api/upload', methods=['POST'])
def upload_file():
    """Handle file uploads."""
    if 'files' not in request.files:
        return jsonify({'success': False, 'error': 'No files provided'}), 400
    
    files = request.files.getlist('files')
    uploaded = []
    errors = []
    max_size = get_file_size_limit()
    
    for file in files:
        if file.filename == '':
            continue
        
        # Check file size
        file.seek(0, 2)
        size = file.tell()
        file.seek(0)
        
        if size > max_size:
            errors.append(f"{file.filename}: File too large (max: {format_file_size(max_size)})")
            continue
        
        # Check allowed extensions
        if allowed_file(file.filename, ALLOWED_PDF | ALLOWED_IMAGES):
            filename = secure_filename(file.filename)
            # Add timestamp to avoid overwrites
            name, ext = os.path.splitext(filename)
            timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
            filename = f"{name}_{timestamp}{ext}"
            
            filepath = os.path.join(UPLOAD_FOLDER, filename)
            file.save(filepath)
            uploaded.append({'name': filename, 'size': format_file_size(size)})
        else:
            errors.append(f"{file.filename}: Invalid file type")
    
    return jsonify({
        'success': True,
        'uploaded': uploaded,
        'errors': errors
    })


@app.route('/api/files', methods=['GET'])
def list_files():
    """List all files."""
    files_list = []
    
    for folder, is_output in [(UPLOAD_FOLDER, False), (OUTPUT_FOLDER, True)]:
        for filename in os.listdir(folder):
            filepath = os.path.join(folder, filename)
            if os.path.isfile(filepath):
                info = get_file_info(filepath)
                info['is_output'] = is_output
                files_list.append(info)
    
    files_list.sort(key=lambda x: x['modified'], reverse=True)
    return jsonify({'files': files_list})


@app.route('/api/files/<filename>', methods=['DELETE'])
def delete_file(filename):
    """Delete a file."""
    filename = secure_filename(filename)
    
    # Check both folders
    for folder in [UPLOAD_FOLDER, OUTPUT_FOLDER]:
        filepath = os.path.join(folder, filename)
        if os.path.exists(filepath):
            os.remove(filepath)
            return jsonify({'success': True, 'message': f'{filename} deleted'})
    
    return jsonify({'success': False, 'error': 'File not found'}), 404


@app.route('/api/merge', methods=['POST'])
def merge_pdfs():
    """Merge multiple PDFs into one."""
    if 'files' not in request.files:
        return jsonify({'success': False, 'error': 'No files provided'}), 400
    
    files = request.files.getlist('files')
    if len(files) < 2:
        return jsonify({'success': False, 'error': 'At least 2 PDFs required'}), 400
    
    try:
        merger = PdfMerger()
        
        # Get file order from form data
        order = request.form.get('order', '')
        if order:
            order = [int(i) for i in order.split(',')]
            files = [files[i] for i in order if i < len(files)]
        
        for file in files:
            if file.filename and allowed_file(file.filename, ALLOWED_PDF):
                merger.append(file)
        
        # Generate output filename
        output_name = request.form.get('output_name', 'merged')
        output_name = secure_filename(output_name) or 'merged'
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        output_filename = f"{output_name}_{timestamp}.pdf"
        output_path = os.path.join(OUTPUT_FOLDER, output_filename)
        
        merger.write(output_path)
        merger.close()
        
        file_info = get_file_info(output_path)
        return jsonify({
            'success': True,
            'filename': output_filename,
            'size': file_info['size_formatted']
        })
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


@app.route('/api/convert', methods=['POST'])
def convert_images():
    """Convert images to PDF."""
    if 'files' not in request.files:
        return jsonify({'success': False, 'error': 'No files provided'}), 400
    
    files = request.files.getlist('files')
    if not files:
        return jsonify({'success': False, 'error': 'No valid images provided'}), 400
    
    try:
        images = []
        for file in files:
            if file.filename and allowed_file(file.filename, ALLOWED_IMAGES):
                img = Image.open(file)
                # Convert to RGB if necessary (for PNG with transparency, etc.)
                if img.mode in ('RGBA', 'LA', 'P'):
                    background = Image.new('RGB', img.size, (255, 255, 255))
                    if img.mode == 'P':
                        img = img.convert('RGBA')
                    background.paste(img, mask=img.split()[-1] if img.mode == 'RGBA' else None)
                    img = background
                elif img.mode != 'RGB':
                    img = img.convert('RGB')
                images.append(img)
        
        if not images:
            return jsonify({'success': False, 'error': 'No valid images to convert'}), 400
        
        # Generate output filename
        output_name = request.form.get('output_name', 'converted')
        output_name = secure_filename(output_name) or 'converted'
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        output_filename = f"{output_name}_{timestamp}.pdf"
        output_path = os.path.join(OUTPUT_FOLDER, output_filename)
        
        # Save as PDF
        if len(images) == 1:
            images[0].save(output_path, 'PDF')
        else:
            images[0].save(output_path, 'PDF', save_all=True, append_images=images[1:])
        
        file_info = get_file_info(output_path)
        return jsonify({
            'success': True,
            'filename': output_filename,
            'size': file_info['size_formatted']
        })
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


@app.route('/api/compress', methods=['POST'])
def compress_pdf():
    """Compress a PDF file."""
    if 'file' not in request.files:
        return jsonify({'success': False, 'error': 'No file provided'}), 400
    
    file = request.files['file']
    if not file.filename or not allowed_file(file.filename, ALLOWED_PDF):
        return jsonify({'success': False, 'error': 'Invalid PDF file'}), 400
    
    quality = request.form.get('quality', 'medium')
    target_size = request.form.get('target_size', '')  # Optional target size in KB
    
    try:
        # Read the PDF
        reader = PdfReader(file)
        writer = PdfWriter()
        
        # Get original size
        file.seek(0, 2)
        original_size = file.tell()
        file.seek(0)
        
        # Copy pages
        for page in reader.pages:
            writer.add_page(page)
        
        # Apply compression based on quality
        if quality == 'low':
            # Maximum compression
            for page in writer.pages:
                page.compress_content_streams()
            writer.add_metadata(reader.metadata or {})
        elif quality == 'high':
            # Minimal compression (preserve quality)
            pass
        else:
            # Medium compression
            for page in writer.pages:
                page.compress_content_streams()
        
        # Remove unused objects
        writer._objects = [obj for obj in writer._objects if obj is not None]
        
        # Generate output filename
        original_name = os.path.splitext(secure_filename(file.filename))[0]
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        output_filename = f"{original_name}_compressed_{timestamp}.pdf"
        output_path = os.path.join(OUTPUT_FOLDER, output_filename)
        
        with open(output_path, 'wb') as output_file:
            writer.write(output_file)
        
        # Get compressed size
        compressed_size = os.path.getsize(output_path)
        reduction = ((original_size - compressed_size) / original_size) * 100 if original_size > 0 else 0
        
        return jsonify({
            'success': True,
            'filename': output_filename,
            'original_size': format_file_size(original_size),
            'compressed_size': format_file_size(compressed_size),
            'reduction': f"{reduction:.1f}%"
        })
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


@app.route('/download/<filename>')
def download_file(filename):
    """Download a file."""
    filename = secure_filename(filename)
    
    # Check output folder first, then uploads
    for folder in [OUTPUT_FOLDER, UPLOAD_FOLDER]:
        filepath = os.path.join(folder, filename)
        if os.path.exists(filepath):
            return send_file(filepath, as_attachment=True)
    
    flash('File not found', 'error')
    return redirect(url_for('files'))


@app.route('/api/download-to-folder', methods=['POST'])
def download_to_folder():
    """Download file to a specific folder (user's download folder or custom path)."""
    data = request.get_json()
    filename = secure_filename(data.get('filename', ''))
    destination = data.get('destination', '')
    
    if not filename:
        return jsonify({'success': False, 'error': 'No filename provided'}), 400
    
    # Find the source file
    source_path = None
    for folder in [OUTPUT_FOLDER, UPLOAD_FOLDER]:
        filepath = os.path.join(folder, filename)
        if os.path.exists(filepath):
            source_path = filepath
            break
    
    if not source_path:
        return jsonify({'success': False, 'error': 'File not found'}), 404
    
    try:
        # Default to user's Downloads folder if no destination specified
        if not destination:
            destination = os.path.join(os.path.expanduser('~'), 'Downloads')
        
        # Ensure destination exists
        os.makedirs(destination, exist_ok=True)
        
        # Copy file to destination
        dest_path = os.path.join(destination, filename)
        
        # Handle duplicate filenames
        if os.path.exists(dest_path):
            name, ext = os.path.splitext(filename)
            counter = 1
            while os.path.exists(dest_path):
                dest_path = os.path.join(destination, f"{name}_{counter}{ext}")
                counter += 1
        
        import shutil
        shutil.copy2(source_path, dest_path)
        
        return jsonify({
            'success': True,
            'message': f'File saved to {dest_path}',
            'path': dest_path
        })
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


if __name__ == '__main__':
    app.run(debug=True, port=5000)
