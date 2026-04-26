# Bridge Connect - Communication App for Different Abilities
# python -m venv venv
# source venv/bin/activate
# pip install -r requirements.txt

from flask import Flask, render_template, Response, request, jsonify, session, redirect, url_for
from flask_socketio import SocketIO, emit, join_room, leave_room
import pickle
import cv2
import mediapipe as mp
import numpy as np
import warnings
import speech_recognition as sr
import pyttsx3
import random
import json
from datetime import datetime, timedelta
import threading
import queue
import os

# Suppress specific warnings
warnings.filterwarnings("ignore", message="SymbolDatabase.GetPrototype() is deprecated. Please use message_factory.GetMessageClass() instead.")
warnings.filterwarnings("ignore", category=UserWarning, module="sklearn")
warnings.filterwarnings("ignore", message="Trying to unpickle estimator.*when using version.*")

app = Flask(__name__)
app.config['SECRET_KEY'] = 'bridge_connect_secret!'
app.config['PERMANENT_SESSION_LIFETIME'] = timedelta(hours=24)  # Session lasts 24 hours

socketio = SocketIO(app, cors_allowed_origins="*")

# Load sign language model
try:
    model_dict = pickle.load(open('./model.p', 'rb'))
    model = model_dict['model']
except Exception as e:
    print("Error loading the model:", e)
    model = None

# Global variables for user management
users = {}  # {user_id: {ability, room, partner_id}}
waiting_users = []  # List of users waiting for connections
rooms = {}  # {room_id: {user1_id, user2_id}}
webrtc_rooms = {}  # {room_id: {peer_connections}}

# Sign language word accumulation
sign_words = {}  # {user_id: current_word}
last_sign_time = {}  # {user_id: timestamp_of_last_sign}
SIGN_TIMEOUT = 1.5  # seconds to wait before considering a word complete

# Initialize text-to-speech engine
tts_engine = pyttsx3.init()
tts_engine.setProperty('rate', 150)

# Sign language labels
labels_dict = {
    0: 'A', 1: 'B', 2: 'C', 3: 'D', 4: 'E', 5: 'F', 6: 'G', 7: 'H', 8: 'I', 9: 'J',
    10: 'K', 11: 'L', 12: 'M', 13: 'N', 14: 'O', 15: 'P', 16: 'Q', 17: 'R', 18: 'S',
    19: 'T', 20: 'U', 21: 'V', 22: 'W', 23: 'X', 24: 'Y', 25: 'Z', 26: 'Hello',
    27: 'Done', 28: 'Thank You', 29: 'I Love you', 30: 'Sorry', 31: 'Please',
    32: 'You are welcome.'
}

class CommunicationManager:
    def __init__(self):
        self.speech_recognizer = sr.Recognizer()
        self.microphone = sr.Microphone()
        
    def speech_to_text(self):
        """Convert speech to text for blind users"""
        try:
            with self.microphone as source:
                self.speech_recognizer.adjust_for_ambient_noise(source, duration=1)
                audio = self.speech_recognizer.listen(source, timeout=5, phrase_time_limit=10)
            
            text = self.speech_recognizer.recognize_google(audio)
            return text
        except sr.UnknownValueError:
            return "Could not understand audio"
        except sr.RequestError:
            return "Speech recognition service unavailable"
        except Exception as e:
            return f"Error: {str(e)}"
    
    def text_to_speech(self, text):
        """Convert text to speech for deaf users"""
        try:
            tts_engine.say(text)
            tts_engine.runAndWait()
            return True
        except Exception as e:
            print(f"TTS Error: {str(e)}")
            return False
    
    def translate_message(self, message, sender_ability, receiver_ability):
        """Translate message based on sender and receiver abilities"""
        translation = {
            'output_type': None,
            'content': message,
            'actions': []
        }
        
        # Define translation logic based on user abilities
        if sender_ability == 'blind' and receiver_ability == 'deaf':
            # Blind (speech) -> Deaf (text + sign)
            translation['output_type'] = 'text_and_sign'
            translation['actions'] = ['display_text', 'generate_sign']
            
        elif sender_ability == 'blind' and receiver_ability == 'mute':
            # Blind (speech) -> Mute (speech)
            translation['output_type'] = 'speech'
            translation['actions'] = ['play_speech']
            
        elif sender_ability == 'deaf' and receiver_ability == 'blind':
            # Deaf (text/sign) -> Blind (speech)
            translation['output_type'] = 'speech'
            translation['actions'] = ['play_speech']
            
        elif sender_ability == 'deaf' and receiver_ability == 'mute':
            # Deaf (text/sign) -> Mute (text/sign)
            translation['output_type'] = 'text_and_sign'
            translation['actions'] = ['display_text', 'generate_sign']
            
        elif sender_ability == 'mute' and receiver_ability == 'blind':
            # Mute (sign) -> Blind (speech)
            translation['output_type'] = 'speech'
            translation['actions'] = ['play_speech']
            
        elif sender_ability == 'mute' and receiver_ability == 'deaf':
            # Mute (sign) -> Deaf (text)
            translation['output_type'] = 'text'
            translation['actions'] = ['display_text']
            
        return translation

comm_manager = CommunicationManager()

@app.route('/')
def index():
    return render_template('bridge_connect.html')

@app.route('/profile')
def profile():
    return render_template('profile.html')

@app.route('/logout')
def logout():
    """Clear session data and redirect to home"""
    print(f"Session before logout: {dict(session)}")
    session.clear()
    print(f"Session after logout: {dict(session)}")
    return redirect(url_for('index'))

@app.route('/video_call')
def video_call():
    return render_template('video_call.html')

@socketio.on('connect')
def handle_connect():
    print('Client connected')
    print(f"Session on connect: {dict(session)}")
    emit('connected', {'status': 'connected'})

@socketio.on('test_connection')
def handle_test_connection(data):
    """Test socket connection"""
    user_id = request.sid
    print(f'Test connection received from {user_id}: {data}')
    print(f"Session on test_connection: {dict(session)}")
    emit('test_response', {'message': 'Connection working!', 'user_id': user_id})

@socketio.on('video_call_connected')
def handle_video_call_connected(data):
    """Handle when user reaches video call page"""
    user_id = request.sid
    print(f'User {user_id} connected to video call')
    
    # Debug session contents
    print(f'Session contents: {dict(session)}')
    
    # Primary: Check if user exists in global users dict
    if user_id in users:
        stored_ability = users[user_id].get('ability')
        print(f"Found stored ability in users dict: {stored_ability}")
        
        # Update last seen timestamp
        users[user_id]['last_seen'] = datetime.now().isoformat()
        
        print(f"Restored user {user_id} ability from users dict: {stored_ability}")
        emit('profile_restored', {'ability': stored_ability})
        
        # Also try to update session for backup
        try:
            session['user_ability'] = stored_ability
            session.permanent = True
        except Exception as e:
            print(f"Warning: Could not update session: {e}")
    else:
        print(f"No stored ability found in users dict for user {user_id}")
        
        # Fallback: Check session
        stored_ability = session.get('user_ability')
        if stored_ability:
            print(f"Found stored ability in session as fallback: {stored_ability}")
            users[user_id] = {
                'ability': stored_ability,
                'room': None,
                'partner_id': None,
                'connected': False,
                'last_seen': datetime.now().isoformat()
            }
            print(f"Restored user {user_id} ability from session: {stored_ability}")
            emit('profile_restored', {'ability': stored_ability})
        else:
            print(f"No ability information found for user {user_id}")
    
    # Check if user was previously connected and restore state
    # This helps maintain connection state after page navigation

@socketio.on('set_user_profile')
def handle_set_profile(data):
    """Set user ability profile"""
    user_id = request.sid
    ability = data.get('ability')  # 'blind', 'deaf', or 'mute'
    
    print(f"Setting user profile for {user_id}: {ability}")
    print(f"Session before setting ability: {dict(session)}")
    
    # Store in session for persistence (may not work with SocketIO)
    try:
        session['user_ability'] = ability
        session.permanent = True  # Make session persist
        print(f"Session after setting ability: {dict(session)}")
        print("Successfully stored ability in session")
    except Exception as e:
        print(f"Warning: Could not store in session: {e}")
    
    # Primary storage: global users dictionary
    users[user_id] = {
        'ability': ability,
        'room': None,
        'partner_id': None,
        'connected': False,
        'last_seen': datetime.now().isoformat()  # Add timestamp for cleanup
    }
    
    print(f"User {user_id} set ability to {ability} and stored in users dict")
    print(f"Current users dict: {users}")
    emit('profile_set', {'ability': ability})

@socketio.on('find_partner')
def handle_find_partner():
    """Find a random partner for video call"""
    user_id = request.sid
    
    print(f"User {user_id} looking for partner...")
    print(f"Current users: {list(users.keys())}")
    print(f"Waiting users: {waiting_users}")
    
    if user_id not in users:
        emit('error', {'message': 'User profile not set'})
        return
    
    # Remove from waiting list if already there
    if user_id in waiting_users:
        waiting_users.remove(user_id)
    
    # Find available partner
    available_partners = [uid for uid in waiting_users if uid != user_id]
    
    print(f"Available partners: {available_partners}")
    
    if available_partners:
        # Connect with available partner
        partner_id = random.choice(available_partners)
        waiting_users.remove(partner_id)
        
        print(f"Connecting {user_id} with {partner_id}")
        
        # Create room
        room_id = f"room_{datetime.now().strftime('%Y%m%d%H%M%S')}_{random.randint(1000, 9999)}"
        
        # Update user info
        users[user_id]['room'] = room_id
        users[user_id]['partner_id'] = partner_id
        users[user_id]['connected'] = True
        
        users[partner_id]['room'] = room_id
        users[partner_id]['partner_id'] = user_id
        users[partner_id]['connected'] = True
        
        rooms[room_id] = {'user1': user_id, 'user2': partner_id}
        
        # Join room
        join_room(room_id)
        join_room(room_id, sid=partner_id)
        
        # Notify both users
        partner_ability = users[partner_id]['ability']
        user_ability = users[user_id]['ability']
        
        emit('partner_found', {
            'room_id': room_id,
            'partner_ability': partner_ability,
            'user_ability': user_ability
        }, room=user_id)
        
        emit('partner_found', {
            'room_id': room_id,
            'partner_ability': user_ability,
            'user_ability': partner_ability
        }, room=partner_id)
        
        print(f"Connected: {user_id} ({user_ability}) with {partner_id} ({partner_ability})")
        
    else:
        # Add to waiting list
        waiting_users.append(user_id)
        emit('waiting', {'message': 'Waiting for a partner...'})
        print(f"User {user_id} added to waiting list")

@socketio.on('end_call')
def handle_end_call():
    """End the current call"""
    user_id = request.sid
    
    if user_id not in users:
        return
    
    partner_id = users[user_id]['partner_id']
    room_id = users[user_id]['room']
    
    if partner_id and partner_id in users:
        # Reset partner
        users[partner_id]['partner_id'] = None
        users[partner_id]['room'] = None
        users[partner_id]['connected'] = False
        
        emit('call_ended', room=partner_id)
    
    # Reset user
    users[user_id]['partner_id'] = None
    users[user_id]['room'] = None
    users[user_id]['connected'] = False
    
    # Remove from room
    if room_id:
        leave_room(room_id)
        if room_id in rooms:
            del rooms[room_id]
    
    # Remove from waiting list
    if user_id in waiting_users:
        waiting_users.remove(user_id)
    
    emit('call_ended', room=user_id)
    print(f"Call ended for user {user_id}")

@socketio.on('send_message')
def handle_send_message(data):
    """Handle message translation and delivery"""
    print(f"DEBUG: send_message event received with data: {data}")
    user_id = request.sid
    
    # Simple broadcast approach - send to all connected users except sender
    message = data.get('message', '')
    message_type = data.get('type', 'text')
    
    print(f"Message received from {user_id}: '{message}' (type: {message_type})")
    
    if not message:
        return
    
    # Get sender's ability if available
    sender_ability = 'unknown'
    if user_id in users:
        sender_ability = users[user_id].get('ability', 'unknown')
    
    # Create translation
    translation = {
        'output_type': 'text',
        'content': message,
        'actions': ['display_text']
    }
    
    print(f"DEBUG: Broadcasting message to all users except {user_id}")
    
    # Send to all connected users except the sender
    emit('receive_message', {
        'message': message,
        'translation': translation,
        'sender_ability': sender_ability,
        'sender_id': user_id
    }, broadcast=True, include_self=False)
    
    # Send confirmation to sender
    emit('message_sent', {
        'message': message,
        'translation': translation
    }, room=user_id)
    
    print(f"DEBUG: Message broadcasted successfully")

@socketio.on('speech_to_text')
def handle_speech_to_text():
    """Convert speech to text for blind users"""
    user_id = request.sid
    
    def process_speech():
        text = comm_manager.speech_to_text()
        print(f"DEBUG: Server-side speech recognized: '{text}' for user {user_id}")
        
        if text and "Error" not in text and "Could not understand" not in text:
            # Broadcast directly as a message
            translation = {
                'output_type': 'text',
                'content': text,
                'actions': ['display_text']
            }
            
            # Determine sender ability
            sender_ability = users[user_id].get('ability', 'unknown') if user_id in users else 'unknown'
            
            # Broadcast to ALL users (including self)
            socketio.emit('receive_message', {
                'message': text,
                'translation': translation,
                'sender_ability': sender_ability,
                'sender_id': user_id,
                'message_type': 'speech'
            }, broadcast=True)
            
            # Also emit confirmation to sender (legacy support if needed, or for specific UI feedback)
            socketio.emit('speech_converted', {'text': text}, room=user_id)
        else:
            # Send error only to requester
            socketio.emit('error', {'message': f"Speech recognition failed: {text}"}, room=user_id)
    
    # Run in separate thread to avoid blocking
    thread = threading.Thread(target=process_speech)
    thread.start()

@socketio.on('text_to_speech')
def handle_text_to_speech(data):
    """Convert text to speech for deaf users"""
    text = data.get('text', '')
    user_id = request.sid
    
    def process_tts():
        success = comm_manager.text_to_speech(text)
        # Use socketio.emit instead of emit to avoid request context issues
        socketio.emit('tts_completed', {'success': success}, room=user_id)
    
    # Run in separate thread to avoid blocking
    thread = threading.Thread(target=process_tts)
    thread.start()

def generate_frames(user_id=None):
    """Generate video frames with sign language detection"""
    cap = cv2.VideoCapture(0)
    mp_hands = mp.solutions.hands
    mp_drawing = mp.solutions.drawing_utils
    mp_drawing_styles = mp.solutions.drawing_styles

    hands = mp_hands.Hands(static_image_mode=True, min_detection_confidence=0.3)

    counter = 0  # Frame counter for skipping processing
    SKIP_FRAMES = 2  # Process 1 out of every 3 frames
    
    # Debounce variables
    current_prediction_buffer = []
    BUFFER_SIZE = 10  # Number of consistent frames required
    last_sent_time = 0
    COOLDOWN_SECONDS = 2.0  # Time before sending same sign again

    print(f"DEBUG: Started video feed for user_id: {user_id}")

    while True:
        data_aux = []
        x_ = []
        y_ = []

        ret, frame = cap.read()
        if not ret:
            break

        frame = cv2.flip(frame, 1)
        H, W, _ = frame.shape
        frame_rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)

        # Skip processing for better performance
        counter += 1
        if counter % (SKIP_FRAMES + 1) != 0:
            ret, buffer = cv2.imencode('.jpg', frame)
            frame_bytes = buffer.tobytes()
            yield (b'--frame\r\n'b'Content-Type: image/jpeg\r\n\r\n' + frame_bytes + b'\r\n')
            continue

        results = hands.process(frame_rgb)
        predicted_character = ""
        
        if results.multi_hand_landmarks:
            for hand_landmarks in results.multi_hand_landmarks:
                mp_drawing.draw_landmarks(
                    frame,
                    hand_landmarks,
                    mp_hands.HAND_CONNECTIONS,
                    mp_drawing_styles.get_default_hand_landmarks_style(),
                    mp_drawing_styles.get_default_hand_connections_style()
                )
                
            for hand_landmarks in results.multi_hand_landmarks:
                for i in range(len(hand_landmarks.landmark)):
                    x = hand_landmarks.landmark[i].x
                    y = hand_landmarks.landmark[i].y
                    x_.append(x)
                    y_.append(y)

            for hand_landmarks in results.multi_hand_landmarks:
                for i in range(len(hand_landmarks.landmark)):
                    x = hand_landmarks.landmark[i].x
                    y = hand_landmarks.landmark[i].y
                    data_aux.append(x - min(x_))
                    data_aux.append(y - min(y_))

            if len(data_aux) == 42:
                try:
                    prediction = model.predict([np.asarray(data_aux)])
                    prediction_proba = model.predict_proba([np.asarray(data_aux)])
                    confidence = max(prediction_proba[0])
                    predicted_character = labels_dict[int(prediction[0])]
                    
                    if confidence > 0.4:  # Lowered confidence threshold for testing
                        current_prediction_buffer.append(predicted_character)
                        if len(current_prediction_buffer) > BUFFER_SIZE:
                            current_prediction_buffer.pop(0)
                        
                        # Check if buffer is consistent (all same character)
                        # Reduced buffer size to 5 for faster response
                        if len(current_prediction_buffer) >= 5 and \
                           all(c == predicted_character for c in current_prediction_buffer):
                            
                            current_time = datetime.now().timestamp()
                            
                            # Only send if we haven't sent recently or it's a different character (logic could be refined)
                            # Here: User wants "automatically send each word/letter and not store it"
                            # We only send if it's been a while (throttle) to avoid spamming
                            
                            current_user = user_id or (list(users.keys())[0] if users else None)
                            
                            current_user = user_id or (list(users.keys())[0] if users else None)
                            
                            if current_user and (current_time - last_sent_time > COOLDOWN_SECONDS):
                                print(f"Confident Sign Detected: '{predicted_character}'")
                                
                                # Simplified: Backend only provides local feedback
                                # Frontend will handle sharing via send_message event
                                try:
                                    # print(f"DEBUG: Internal detection feedback for {current_user}")
                                    socketio.emit('sign_detected', {
                                        'text': predicted_character,
                                        'confidence': confidence
                                    }, room=current_user)
                                except Exception as e:
                                    print(f"Error emitting sign_detected: {e}") 
                                
                                last_sent_time = current_time
                                current_prediction_buffer = [] # Reset buffer after send
                    
                except Exception as e:
                    pass
        else:
            # Reset buffer if hand lost
            current_prediction_buffer = []

        # Draw bounding box
        if results.multi_hand_landmarks and predicted_character and x_ and y_:
            x1 = int(min(x_) * W) - 10
            y1 = int(min(y_) * H) - 10
            x2 = int(max(x_) * W) - 10
            y2 = int(max(y_) * H) - 10
            
            cv2.rectangle(frame, (x1, y1), (x2, y2), (0, 0, 0), 4)
            cv2.putText(frame, f"{predicted_character}", 
                       (x1, y1 - 10), cv2.FONT_HERSHEY_SIMPLEX, 1.3, (0, 0, 0), 3, cv2.LINE_AA)

        ret, buffer = cv2.imencode('.jpg', frame)
        frame_bytes = buffer.tobytes()
        yield (b'--frame\r\n'b'Content-Type: image/jpeg\r\n\r\n' + frame_bytes + b'\r\n')

@app.route('/video_feed')
def video_feed():
    user_id = request.args.get('user_id')
    return Response(generate_frames(user_id), mimetype='multipart/x-mixed-replace; boundary=frame')

@socketio.on('webrtc_offer')
def handle_webrtc_offer(data):
    """Handle WebRTC offer for peer connection"""
    user_id = request.sid
    room_id = data.get('room_id')
    offer = data.get('offer')
    
    if user_id not in users or not users[user_id]['partner_id']:
        emit('error', {'message': 'Not connected to a partner'})
        return
    
    partner_id = users[user_id]['partner_id']
    
    # Forward offer to partner
    emit('webrtc_offer_received', {
        'offer': offer,
        'from_user': user_id
    }, room=partner_id)

@socketio.on('webrtc_answer')
def handle_webrtc_answer(data):
    """Handle WebRTC answer for peer connection"""
    user_id = request.sid
    room_id = data.get('room_id')
    answer = data.get('answer')
    
    if user_id not in users or not users[user_id]['partner_id']:
        emit('error', {'message': 'Not connected to a partner'})
        return
    
    partner_id = users[user_id]['partner_id']
    
    # Forward answer to partner
    emit('webrtc_answer_received', {
        'answer': answer,
        'from_user': user_id
    }, room=partner_id)

@socketio.on('webrtc_ice_candidate')
def handle_webrtc_ice_candidate(data):
    """Handle WebRTC ICE candidate for peer connection"""
    user_id = request.sid
    candidate = data.get('candidate')
    
    if user_id not in users or not users[user_id]['partner_id']:
        emit('error', {'message': 'Not connected to a partner'})
        return
    
    partner_id = users[user_id]['partner_id']
    
    # Forward ICE candidate to partner
    emit('webrtc_ice_candidate_received', {
        'candidate': candidate,
        'from_user': user_id
    }, room=partner_id)

@socketio.on('disconnect')
def handle_disconnect():
    """Handle client disconnection"""
    user_id = request.sid
    
    if user_id in users:
        # End call if in one
        if users[user_id]['connected']:
            handle_end_call()
        
        # Remove from waiting list
        if user_id in waiting_users:
            waiting_users.remove(user_id)
        
        # Remove user
        del users[user_id]
    
    print(f'Client {user_id} disconnected')

if __name__ == '__main__':
    print("Starting Bridge Connect Server...")
    print("Available features:")
    print("- Sign language recognition")
    print("- Speech-to-text conversion")
    print("- Text-to-speech conversion")
    print("- Random video call matching")
    print("- Real-time translation between abilities")
    socketio.run(app, debug=True, host='0.0.0.0', port=5000)
