import os
import threading
import queue
import time
import subprocess
import tempfile
import shutil
import zipfile
import json
from werkzeug.utils import secure_filename
from flask import Flask, render_template, request, Response, jsonify, send_from_directory
from core import MusicDecryptor

app = Flask(__name__)
decryptor = MusicDecryptor()

# Create a temp directory for uploads
UPLOAD_FOLDER = os.path.join(tempfile.gettempdir(), 'music_decryptor_uploads')
if not os.path.exists(UPLOAD_FOLDER):
    os.makedirs(UPLOAD_FOLDER)

# Store decrypted files info in memory for simplicity (session based in real app)
# Map batch_id -> list of file info
decrypted_batches = {}

@app.route('/')
def index():
    return render_template('index.html')

@app.route('/api/browse')
def browse():
    path = request.args.get('path', '')
    if not path:
        # Default to user home or drives
        path = os.path.expanduser('~')
    
    try:
        items = []
        # If on windows and path is empty/root-like, maybe list drives?
        # For simplicity, let's just list the given path
        if os.path.isdir(path):
            for item in os.listdir(path):
                full_path = os.path.join(path, item)
                if os.path.isdir(full_path):
                    items.append({'name': item, 'path': full_path, 'type': 'dir'})
            items.sort(key=lambda x: x['name'].lower())
        
        return jsonify({'current': path, 'items': items})
    except Exception as e:
        return jsonify({'error': str(e)}), 400

@app.route('/api/dialog/folder')
def dialog_folder():
    """Open a native folder selection dialog using PowerShell."""
    try:
        ps_script = """
        Add-Type -AssemblyName System.Windows.Forms
        $f = New-Object System.Windows.Forms.FolderBrowserDialog
        $f.ShowNewFolderButton = $true
        $result = $f.ShowDialog()
        if ($result -eq 'OK') {
            Write-Output $f.SelectedPath
        }
        """
        # Run PowerShell command
        result = subprocess.run(
            ["powershell", "-Command", ps_script], 
            capture_output=True, 
            text=True, 
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
        )
        
        path = result.stdout.strip()
        if path:
            return jsonify({'path': path})
        else:
            return jsonify({'path': None}) # User cancelled
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/upload', methods=['POST'])
def upload_files():
    """Handle file uploads via drag and drop."""
    if 'files[]' not in request.files:
        return jsonify({'error': 'No files provided'}), 400
    
    files = request.files.getlist('files[]')
    
    # Create a unique subfolder for this batch
    batch_id = str(int(time.time()))
    batch_dir = os.path.join(UPLOAD_FOLDER, batch_id)
    os.makedirs(batch_dir, exist_ok=True)
    
    uploaded_files = []
    saved_count = 0
    for file in files:
        if file.filename:
            filename = os.path.basename(file.filename) 
            file.save(os.path.join(batch_dir, filename))
            uploaded_files.append(filename)
            saved_count += 1
            
    return jsonify({
        'path': batch_dir,
        'count': saved_count,
        'files': uploaded_files,
        'message': f'Uploaded {saved_count} files successfully'
    })

@app.route('/download/<path:filename>')
def download_file(filename):
    return send_from_directory(UPLOAD_FOLDER, filename, as_attachment=True)

@app.route('/files/<path:filename>')
def serve_file(filename):
    """Serve file for playback (not as attachment)."""
    return send_from_directory(UPLOAD_FOLDER, filename)

@app.route('/api/batch-download', methods=['POST'])
def batch_download():
    """Download multiple files as a zip archive."""
    data = request.json
    files = data.get('files', [])
    
    if not files:
        return jsonify({'error': 'No files specified'}), 400

    try:
        # Create a temp zip file
        zip_filename = f"batch_download_{int(time.time())}.zip"
        zip_path = os.path.join(UPLOAD_FOLDER, zip_filename)
        
        with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED) as zipf:
            for file_rel_path in files:
                # file_rel_path should be something like "result_12345/song.flac"
                # We need to make sure it exists in UPLOAD_FOLDER
                full_path = os.path.join(UPLOAD_FOLDER, file_rel_path)
                
                # Security check to ensure we don't traverse up
                if not os.path.abspath(full_path).startswith(os.path.abspath(UPLOAD_FOLDER)):
                    continue
                    
                if os.path.exists(full_path):
                    # Add to zip with just the filename, flattening the structure
                    zipf.write(full_path, os.path.basename(full_path))
        
        return send_from_directory(UPLOAD_FOLDER, zip_filename, as_attachment=True)
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/stream')
def stream():
    input_dir = request.args.get('input_dir')
    
    if not input_dir:
         return Response("data: Error: Missing input directory\n\n", mimetype='text/event-stream')

    # Create a temp output directory
    output_dir = os.path.join(tempfile.gettempdir(), 'music_decryptor_out_' + str(int(time.time())))
    os.makedirs(output_dir, exist_ok=True)

    log_queue = queue.Queue()

    def log_callback(msg):
        log_queue.put(msg)

    def run_decryption_and_process():
        try:
            decrypted_files = decryptor.decrypt_dir(input_dir, output_dir, log_callback)
            
            if not decrypted_files:
                log_queue.put("No files decrypted.")
                return

            # Move decrypted files to UPLOAD_FOLDER for serving
            # Create a dedicated folder for this session results to avoid name collision?
            # For simplicity, we put them in UPLOAD_FOLDER root or a subfolder.
            # Let's put them in a subfolder.
            result_id = f"result_{int(time.time())}"
            result_dir = os.path.join(UPLOAD_FOLDER, result_id)
            os.makedirs(result_dir, exist_ok=True)
            
            file_list = []
            for file_path in decrypted_files:
                filename = os.path.basename(file_path)
                dest_path = os.path.join(result_dir, filename)
                shutil.copy2(file_path, dest_path)
                
                # relative path for url
                rel_path = f"{result_id}/{filename}"
                file_list.append({
                    'name': filename,
                    'url': f"/files/{rel_path}",
                    'downloadUrl': f"/download/{rel_path}",
                    'relPath': rel_path # helper for batch download
                })

            log_callback(f"Decryption complete. {len(file_list)} files ready.")
            
            # Send file list as a special JSON message
            json_data = json.dumps(file_list)
            log_queue.put(f"[FILES]{json_data}")
            
        except Exception as e:
            log_queue.put(f"Error: {str(e)}")
        finally:
            log_queue.put(None) # Signal end
            # Cleanup output_dir
            try:
                shutil.rmtree(output_dir, ignore_errors=True)
            except:
                pass

    thread = threading.Thread(target=run_decryption_and_process)
    thread.start()

    def generate():
        while True:
            msg = log_queue.get()
            if msg is None:
                yield "data: [DONE]\n\n"
                break
            yield f"data: {msg}\n\n"

    return Response(generate(), mimetype='text/event-stream')

if __name__ == '__main__':
    app.run(debug=True, port=5000)
