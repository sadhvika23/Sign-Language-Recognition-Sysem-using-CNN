
import os
import sys
import subprocess
import shutil

def run_command(command):
    """Run a system command and print output."""
    print(f"Running: {command}")
    try:
        subprocess.check_call(command, shell=True)
        return True
    except subprocess.CalledProcessError as e:
        print(f"Error running command: {e}")
        return False

def check_shadowing():
    """Check for files OR DIRECTORIES that shadow library names."""
    print("\n[1/4] Checking for shadowing objects...")
    
    cwd = os.getcwd()
    shadows = ['mediapipe', 'mediapipe.py', 'code.py'] 
    
    found_shadow = False
    for name in shadows:
        path = os.path.join(cwd, name)
        if os.path.exists(path):
            print(f"WARNING: Found '{name}' in current directory: {path}")
            print(f"This is DEFINITELY causing the AttributeError.")
            
            new_name = name + "_backup"
            try:
                os.rename(path, os.path.join(cwd, new_name))
                print(f" -> Renamed '{name}' to '{new_name}'")
                found_shadow = True
            except Exception as e:
                print(f" -> Failed to rename '{name}': {e}")
                print(" -> PLEASE MANUALLY RENAME OR DELETE THIS FOLDER/FILE.")
                
    if not found_shadow:
        print("No obvious shadowing files/folders found.")

def diagnose_import():
    """Diagnose where mediapipe is being imported from."""
    print("\n[DIAGNOSTIC] Checking import source...")
    try:
        import mediapipe as mp
        print(f"Imported 'mediapipe' successfully.")
        if hasattr(mp, '__file__'):
            print(f"Source file: {mp.__file__}")
        else:
            print("Source: (namespace package or no __file__ attribute)")
            print(f"Path: {getattr(mp, '__path__', 'No __path__')}")
            
        if hasattr(mp, 'solutions'):
            print("Attribute 'solutions' exists.")
        else:
            print("Attribute 'solutions' DOES NOT exist.")
            print(f"Dir(mp): {dir(mp)}")
            
    except Exception as e:
        print(f"Import failed during diagnostic: {e}")

def reinstall_dependencies():
    """Reinstall mediapipe and opencv."""
    print("\n[2/4] Reinstalling MediaPipe and OpenCV...")
    
    python_exe = sys.executable
    
    # Force uninstall everything potentialy conflicting
    run_command(f'"{python_exe}" -m pip uninstall -y mediapipe mediapipe-silicon opencv-python protobuf')
    
    # Install specific versions known to work
    # Protobuf 3.20.x is often more stable for MediaPipe than 4.x on Windows
    print("Installing clean versions...")
    run_command(f'"{python_exe}" -m pip install "protobuf<4.0.0" "mediapipe==0.10.9" "opencv-python"')

def verify_installation():
    """Verify that mediapipe can be imported correctly."""
    print("\n[3/4] Verifying installation...")
    
    # Run diagnostic inside the subprocess too in case environment differs
    python_exe = sys.executable
    script = "import mediapipe as mp; print('FILE:', getattr(mp, '__file__', 'No File')); print('SOLUTIONS:', hasattr(mp, 'solutions'))"
    
    try:
        subprocess.check_call([python_exe, "-c", script])
        print("\n------------------------------------------------")
        print("  VERIFICATION SUCCESSFUL!  ")
        print("------------------------------------------------")
        return True
    except subprocess.CalledProcessError:
        print("\n------------------------------------------------")
        print("  VERIFICATION FAILED  ")
        print("------------------------------------------------")
        return False

def main():
    print("========================================")
    print("   MediaPipe Deep Fixer v2              ")
    print("========================================")
    
    check_shadowing()
    diagnose_import()
    reinstall_dependencies()
    verify_installation()
    
    input("\nPress Enter to exit...")

if __name__ == "__main__":
    main()
