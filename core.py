import frida
import os
import hashlib
import logging
from typing import Callable, Optional, List

class MusicDecryptor:
    def __init__(self):
        self.script = None
        self.session = None

    def attach(self):
        """Attach to QQMusic process and load the script."""
        try:
            self.session = frida.attach("QQMusic.exe")
            with open("hook_qq_music.js", "r", encoding="utf-8") as f:
                script_content = f.read()
            self.script = self.session.create_script(script_content)
            self.script.load()
            return True, "Successfully attached to QQMusic."
        except Exception as e:
            return False, f"Failed to attach to QQMusic: {str(e)}"

    def detach(self):
        """Detach from the process."""
        if self.session:
            self.session.detach()
            self.session = None
            self.script = None

    def decrypt_dir(self, input_dir: str, output_dir: str, log_callback: Optional[Callable[[str], None]] = None) -> List[str]:
        """
        Decrypt all supported files in the input directory.
        
        Args:
            input_dir: Directory containing encrypted files.
            output_dir: Directory to save decrypted files.
            log_callback: Function to call with log messages.
            
        Returns:
            List of decrypted file paths.
        """
        decrypted_files = []
        
        def log(msg):
            if log_callback:
                log_callback(msg)
            else:
                logging.info(msg)

        if not os.path.exists(input_dir):
            log(f"Error: Input directory {input_dir} does not exist.")
            return decrypted_files

        # Ensure absolute paths
        input_dir = os.path.abspath(input_dir)
        output_dir = os.path.abspath(output_dir)

        if not self.session:
            success, msg = self.attach()
            log(msg)
            if not success:
                return decrypted_files

        if not os.path.exists(output_dir):
            log(f"Creating output directory: {output_dir}")
            os.makedirs(output_dir)

        log(f"Scanning directory: {input_dir}")
        
        count = 0
        for root, dirs, files in os.walk(input_dir):
            for file in files:
                file_path = os.path.splitext(file)
                
                # only mflac and mgg
                if file_path[-1] in [".mflac", ".mgg"]:
                    log(f"Processing {file}...")
                    
                    # determine new extension
                    new_ext = file_path[-1].replace("mflac", "flac").replace("mgg", "ogg")
                    new_filename = "".join(file_path[:-1]) + new_ext # Reconstruct filename correctly
                    
                    # check if file exists
                    output_file_path = os.path.join(output_dir, new_filename)
                    if os.path.exists(output_file_path):
                        log(f"File {new_filename} already exists, skipping...")
                        # Even if exists, we count it as result for download purposes
                        decrypted_files.append(output_file_path)
                        continue

                    # Temp file path using hash to avoid collision
                    tmp_filename = hashlib.md5(file.encode()).hexdigest()
                    tmp_file_path = os.path.join(output_dir, tmp_filename)
                    tmp_file_path = os.path.abspath(tmp_file_path)
                    
                    try:
                        # invoke script
                        self.script.exports_sync.decrypt(os.path.join(root, file), tmp_file_path)
                        
                        # rename
                        if os.path.exists(output_file_path):
                            os.remove(output_file_path) # Overwrite if race condition or previous check failed
                        os.rename(tmp_file_path, output_file_path)
                        log(f"Success: {new_filename}")
                        count += 1
                        decrypted_files.append(output_file_path)
                    except Exception as e:
                        log(f"Error decrypting {file}: {str(e)}")
                        if os.path.exists(tmp_file_path):
                            try:
                                os.remove(tmp_file_path)
                            except:
                                pass

        log(f"Done. Decrypted {count} files.")
        return decrypted_files
