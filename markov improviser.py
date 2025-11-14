import tkinter as tk
import time
import threading
from mido import MidiFile, MidiTrack, Message
import mido
from supercollider import Server, Synth
import pygame
import random
from collections import defaultdict
from music21 import converter, key, environment, note, stream
from PIL import ImageTk, Image
import os

server = Server()

# MIDI input
midi_input = None
available_ports = mido.get_input_names()
for name in available_ports:
    print(name)
    midi_input = mido.open_input(name)
    break

# Global variables
active_synths = {}
recording = False
recorded_notes = []
recording_start_time = 0
MIDI_FILE = None
NOTE_RANGE = list(range(60, 73))  # C4 (60) to C5 (72)

# MIDI message handler
def handle_midi():
    while True:
        for msg in midi_input.iter_pending():
            if msg.type == 'note_on' and msg.velocity > 0:
                freq = 440 * 2 ** ((msg.note - 69) / 12)
                synth = Synth(server, "sine", {"freq": freq, "gain": msg.velocity / 127.0})
                active_synths[msg.note] = synth
                if recording:
                    msg.time = time.time()
                    recorded_notes.append(msg)
            elif msg.type == 'note_off' or (msg.type == 'note_on' and msg.velocity == 0):
                if msg.note in active_synths:
                    active_synths[msg.note].free()
                    del active_synths[msg.note]
                if recording:
                    msg.time = time.time()
                    recorded_notes.append(msg)

# Save recorded MIDI to file
def save_midi():
    mid = MidiFile()
    track = MidiTrack()
    mid.tracks.append(track)
    prev_time = 0
    for msg in recorded_notes:
        current_time = int((msg.time - recording_start_time) * 1000)
        msg.time = current_time - prev_time
        prev_time = current_time
        track.append(msg)
    mid.save("recorded_output.mid")
    print("MIDI file saved.")

# Recording function
def start_recording():
    global recording, recorded_notes, recording_start_time
    recording = True
    recorded_notes = []
    recording_start_time = time.time()
    status_label.config(text="Recording for 20 seconds...")

    def stop_recording():
        global recording
        recording = False
        save_midi()
        status_label.config(text="Generating Markov melody...")
        process_markov(selected_start_note.get())

    recording = True
    recorded_notes = []
    recording_start_time = time.time()
    status_label.config(text="Recording... Press Stop when done.")

def stop_recording():
    global recording
    if not recording:
        return
    recording = False
    save_midi()
    status_label.config(text="Generating Markov melody...")
    process_markov(selected_start_note.get())

# MARKOV MODEL PART
def extract_notes_and_durations(midi_file_path):
    midi = MidiFile(midi_file_path)
    notes = []
    time_since_last = 0

    for track in midi.tracks:
        for msg in track:
            if not msg.is_meta:
                time_since_last += msg.time
                if msg.type == 'note_on' and msg.velocity > 0:
                    notes.append(msg.note)
                    time_since_last = 0
    return notes

def build_transition_matrix(notes):
    transition_matrix = defaultdict(lambda: defaultdict(int))
    for i in range(len(notes) - 1):
        current_note = notes[i]
        next_note = notes[i + 1]
        transition_matrix[current_note][next_note] += 1

    for current_note, transitions in transition_matrix.items():
        total_transitions = sum(transitions.values())
        for next_note in transitions:
            transition_matrix[current_note][next_note] /= total_transitions

    for note in NOTE_RANGE:
        if note not in transition_matrix:
            transition_matrix[note] = defaultdict(int)

    # Calculate user-controlled smoothing factor
    base_smoothing = 0.002
    raw_value = max(0, w.get()) 
    scaled = 0.00065 * (raw_value ** 0.8)
    smoothing = max(base_smoothing, min(0.01, scaled))

    for current_note in NOTE_RANGE:
        total_transitions = sum(transition_matrix[current_note].values())
        for next_note in NOTE_RANGE:
            if next_note not in transition_matrix[current_note]:
                transition_matrix[current_note][next_note] = smoothing
            transition_matrix[current_note][next_note] /= total_transitions + len(NOTE_RANGE) * smoothing

    return transition_matrix

def get_scale_notes():
    scale_name = selected_scale.get()
    if scale_name == "No Scale":
        return None

    tonic_name, mode = scale_name.split()
    name_to_midi = {
        "C": 60, "C#": 61, "D": 62, "D#": 63, "E": 64,
        "F": 65, "F#": 66, "G": 67, "G#": 68, "A": 69,
        "A#": 70, "B": 71
    }
    tonic_midi = name_to_midi[tonic_name]

    intervals = [2, 2, 1, 2, 2, 2, 1]
    scale_notes = [tonic_midi]
    current = tonic_midi
    for step in intervals[:-1]:
        current += step
        scale_notes.append(current)

    all_octaves = []
    for octave_shift in [-12, 0, 12]:
        for n in scale_notes:
            m = n + octave_shift
            if 0 <= m <= 127:
                all_octaves.append(m)

    return set(all_octaves)

def generate_next_note(current_note, transition_matrix):
    """
    Choose the next note based on the current note and the transition matrix.
    Returns a MIDI note number.
    """
    if current_note not in transition_matrix or not transition_matrix[current_note]:
        return random.choice(NOTE_RANGE)
    
    next_notes = list(transition_matrix[current_note].keys())
    probabilities = list(transition_matrix[current_note].values())
    
    return random.choices(next_notes, weights=probabilities, k=1)[0]

def generate_melody(start_note, length, transition_matrix):
    if isinstance(start_note, str):
        note_map = {"C":60,"C#":61,"D":62,"D#":63,"E":64,"F":65,"F#":66,
                    "G":67,"G#":68,"A":69,"A#":70,"B":71}
        start_note = note_map.get(start_note, 60)

    allowed_scale_notes = get_scale_notes()
    melody = [start_note]
    current_note = start_note
    for _ in range(length - 1):
        next_note = generate_next_note(current_note, transition_matrix)
        if next_note is None:
            break
        melody.append(next_note)
        current_note = next_note

    if end_with_cadence.get() and len(melody) >= 2 and allowed_scale_notes is not None:
        from music21 import scale, pitch
        tonic_name = selected_scale.get().split()[0]
        k = scale.MajorScale(tonic_name)
        tonic_pitch = pitch.Pitch(k.tonic).midi
        dominant_pitch = pitch.Pitch(k.getDominant()).midi
        melody[-2:] = [dominant_pitch, tonic_pitch]

    return melody

def melody_to_stream(midi_notes):
    s = stream.Stream()
    for n in midi_notes:
        s.append(note.Note(n))
    return s

def save_midi_from_notes(note_list, output_file):
    midi = MidiFile()
    track = MidiTrack()
    midi.tracks.append(track)

    for n in note_list:
        track.append(Message('note_on', note=n, velocity=64, time=0))
        track.append(Message('note_off', note=n, velocity=64, time=480))  # fixed duration

    midi.save(output_file)

def process_markov(start_note):
    try:
        input_midi_file = 'recorded_output.mid'
        input_notes = extract_notes_and_durations(input_midi_file)
        pitch_matrix = build_transition_matrix(input_notes)

        generated_melody = generate_melody(
            start_note=start_note,
            length=melody_length.get(),
            transition_matrix=pitch_matrix
        )

        output_midi_file = 'markov_recorded_output.mid'
        save_midi_from_notes(generated_melody, output_midi_file)
        global MIDI_FILE
        MIDI_FILE = output_midi_file
        status_label.config(text="Markov melody generated. Press play to listen.")
        print(f"Generated melody saved to '{output_midi_file}'")

    except Exception as e:
        status_label.config(text="Error generating Markov melody.")
        print("Error in Markov processing:", e)


# Set MuseScore path
us = environment.UserSettings()
us['musicxmlPath'] = r"C:\Program Files\MuseScore 3\bin\MuseScore3.exe"
us['musescoreDirectPNGPath'] = r"C:\Program Files\MuseScore 3\bin\MuseScore3.exe"

import tkinter as tk
import time
import threading
from mido import MidiFile, MidiTrack, Message
import mido
from supercollider import Server, Synth
import pygame
import random
from collections import defaultdict
from music21 import converter, key, environment, note, stream
from PIL import ImageTk, Image
import os

server = Server()

# MIDI input
midi_input = None
available_ports = mido.get_input_names()
for name in available_ports:
    if "Arturia MicroLab 0" in name:
        midi_input = mido.open_input(name)
        break

if not midi_input:
    raise Exception("Arturia MicroLab 0 MIDI input not found.")

# Global variables
active_synths = {}
recording = False
recorded_notes = []
recording_start_time = 0
MIDI_FILE = None
NOTE_RANGE = list(range(60, 73))  # C4 (60) to C5 (72)

# MIDI message handler
def handle_midi():
    while True:
        for msg in midi_input.iter_pending():
            if msg.type == 'note_on' and msg.velocity > 0:
                freq = 440 * 2 ** ((msg.note - 69) / 12)
                synth = Synth(server, "sine", {"freq": freq, "gain": msg.velocity / 127.0})
                active_synths[msg.note] = synth
                if recording:
                    msg.time = time.time()
                    recorded_notes.append(msg)
            elif msg.type == 'note_off' or (msg.type == 'note_on' and msg.velocity == 0):
                if msg.note in active_synths:
                    active_synths[msg.note].free()
                    del active_synths[msg.note]
                if recording:
                    msg.time = time.time()
                    recorded_notes.append(msg)

# Save recorded MIDI to file
def play_midi():
    global MIDI_FILE
    if MIDI_FILE and os.path.exists(MIDI_FILE):
        try:
            pygame.mixer.music.load(MIDI_FILE)
            pygame.mixer.music.play()
            status_label.config(text=f"Playing '{os.path.basename(MIDI_FILE)}'")
        except Exception as e:
            status_label.config(text="Error playing MIDI file.")
            print("Error playing MIDI file:", e)
    else:
        status_label.config(text="No MIDI file to play.")

def save_midi():
    mid = MidiFile()
    track = MidiTrack()
    mid.tracks.append(track)
    prev_time = 0
    for msg in recorded_notes:
        current_time = int((msg.time - recording_start_time) * 1000)
        msg.time = current_time - prev_time
        prev_time = current_time
        track.append(msg)
    mid.save("recorded_output.mid")
    print("MIDI file saved.")

# Recording function
def start_recording():
    global recording, recorded_notes, recording_start_time
    recording = True
    recorded_notes = []
    recording_start_time = time.time()
    status_label.config(text="Recording for 20 seconds...")

    def stop_recording():
        global recording
        recording = False
        save_midi()
        status_label.config(text="Generating Markov melody...")
        process_markov(selected_start_note.get())

    recording = True
    recorded_notes = []
    recording_start_time = time.time()
    status_label.config(text="Recording... Press Stop when done.")

def stop_recording():
    global recording
    if not recording:
        return
    recording = False
    save_midi()
    status_label.config(text="Generating Markov melody...")
    process_markov(selected_start_note.get())

# MARKOV MODEL PART
def extract_notes_and_durations(midi_file_path):
    midi = MidiFile(midi_file_path)
    notes = []
    time_since_last = 0

    for track in midi.tracks:
        for msg in track:
            if not msg.is_meta:
                time_since_last += msg.time
                if msg.type == 'note_on' and msg.velocity > 0:
                    notes.append(msg.note)
                    time_since_last = 0
    return notes

def build_transition_matrix(notes):
    transition_matrix = defaultdict(lambda: defaultdict(int))
    for i in range(len(notes) - 1):
        current_note = notes[i]
        next_note = notes[i + 1]
        transition_matrix[current_note][next_note] += 1

    for current_note, transitions in transition_matrix.items():
        total_transitions = sum(transitions.values())
        for next_note in transitions:
            transition_matrix[current_note][next_note] /= total_transitions

    for note in NOTE_RANGE:
        if note not in transition_matrix:
            transition_matrix[note] = defaultdict(int)

    # Calculate user-controlled smoothing factor
    base_smoothing = 0.002
    raw_value = max(0, w.get()) 
    scaled = 0.00065 * (raw_value ** 0.8)
    smoothing = max(base_smoothing, min(0.01, scaled))

    for current_note in NOTE_RANGE:
        total_transitions = sum(transition_matrix[current_note].values())
        for next_note in NOTE_RANGE:
            if next_note not in transition_matrix[current_note]:
                transition_matrix[current_note][next_note] = smoothing
            transition_matrix[current_note][next_note] /= total_transitions + len(NOTE_RANGE) * smoothing

    return transition_matrix

def get_scale_notes():
    scale_name = selected_scale.get()
    if scale_name == "No Scale":
        return None

    tonic_name, mode = scale_name.split()
    name_to_midi = {
        "C": 60, "C#": 61, "D": 62, "D#": 63, "E": 64,
        "F": 65, "F#": 66, "G": 67, "G#": 68, "A": 69,
        "A#": 70, "B": 71
    }
    tonic_midi = name_to_midi[tonic_name]

    intervals = [2, 2, 1, 2, 2, 2, 1]
    scale_notes = [tonic_midi]
    current = tonic_midi
    for step in intervals[:-1]:
        current += step
        scale_notes.append(current)

    all_octaves = []
    for octave_shift in [-12, 0, 12]:
        for n in scale_notes:
            m = n + octave_shift
            if 0 <= m <= 127:
                all_octaves.append(m)

    return set(all_octaves)

def generate_next_note(current_note, transition_matrix):
    """
    Choose the next note based on the current note and the transition matrix.
    Returns a MIDI note number.
    """
    if current_note not in transition_matrix or not transition_matrix[current_note]:
        return random.choice(NOTE_RANGE)
    
    next_notes = list(transition_matrix[current_note].keys())
    probabilities = list(transition_matrix[current_note].values())
    
    return random.choices(next_notes, weights=probabilities, k=1)[0]

def generate_melody(start_note, length, transition_matrix):
    if isinstance(start_note, str):
        note_map = {"C":60,"C#":61,"D":62,"D#":63,"E":64,"F":65,"F#":66,
                    "G":67,"G#":68,"A":69,"A#":70,"B":71}
        start_note = note_map.get(start_note, 60)

    allowed_scale_notes = get_scale_notes()
    melody = [start_note]
    current_note = start_note
    for _ in range(length - 1):
        next_note = generate_next_note(current_note, transition_matrix)
        if next_note is None:
            break
        melody.append(next_note)
        current_note = next_note

    if end_with_cadence.get() and len(melody) >= 2 and allowed_scale_notes is not None:
        from music21 import scale, pitch
        tonic_name = selected_scale.get().split()[0]
        k = scale.MajorScale(tonic_name)
        tonic_pitch = pitch.Pitch(k.tonic).midi
        dominant_pitch = pitch.Pitch(k.getDominant()).midi
        melody[-2:] = [dominant_pitch, tonic_pitch]

    return melody

def melody_to_stream(midi_notes):
    s = stream.Stream()
    for n in midi_notes:
        s.append(note.Note(n))
    return s

def save_midi_from_notes(note_list, output_file):
    midi = MidiFile()
    track = MidiTrack()
    midi.tracks.append(track)

    for n in note_list:
        track.append(Message('note_on', note=n, velocity=64, time=0))
        track.append(Message('note_off', note=n, velocity=64, time=480))  # fixed duration

    midi.save(output_file)

def process_markov(start_note):
    try:
        input_midi_file = 'recorded_output.mid'
        input_notes = extract_notes_and_durations(input_midi_file)
        pitch_matrix = build_transition_matrix(input_notes)

        generated_melody = generate_melody(
            start_note=start_note,
            length=melody_length.get(),
            transition_matrix=pitch_matrix
        )

        output_midi_file = 'markov_recorded_output.mid'
        save_midi_from_notes(generated_melody, output_midi_file)
        global MIDI_FILE
        MIDI_FILE = output_midi_file
        status_label.config(text="Markov melody generated. Press play to listen.")
        print(f"Generated melody saved to '{output_midi_file}'")

    except Exception as e:
        status_label.config(text="Error generating Markov melody.")
        print("Error in Markov processing:", e)


# Set MuseScore path
us = environment.UserSettings()
us['musicxmlPath'] = r"C:\Program Files\MuseScore 3\bin\MuseScore3.exe"
us['musescoreDirectPNGPath'] = r"C:\Program Files\MuseScore 3\bin\MuseScore3.exe"

def generate_score_image():
    try:
        if not os.path.exists("markov_recorded_output.mid"):
            status_label.config(text="No Markov MIDI found.")
            return

        score = converter.parse("markov_recorded_output.mid")
        png_path = score.write('musicxml.png')

        img = Image.open(png_path)

        max_width, max_height = 800, 600
        img.thumbnail((max_width, max_height), Image.Resampling.LANCZOS)

        img_window = tk.Toplevel()
        img_window.title("Generated Music Score")

        tk_img = ImageTk.PhotoImage(img)
        label = tk.Label(img_window, image=tk_img)
        label.image = tk_img  # keep a reference!
        label.pack()

        status_label.config(text="Score image generated.")
    except Exception as e:
        status_label.config(text="Error generating score.")
        print("Error:", e)

# Set MuseScore path
us = environment.UserSettings()
us['musicxmlPath'] = r"C:\Program Files\MuseScore 3\bin\MuseScore3.exe"
us['musescoreDirectPNGPath'] = r"C:\Program Files\MuseScore 3\bin\MuseScore3.exe"

def generate_score_image():
    try:
        if not os.path.exists("markov_recorded_output.mid"):
            status_label.config(text="No Markov MIDI found.")
            return

        score = converter.parse("markov_recorded_output.mid")
        png_path = score.write('musicxml.png')

        img = Image.open(png_path)

        max_width, max_height = 800, 600
        img.thumbnail((max_width, max_height), Image.Resampling.LANCZOS)

        img_window = tk.Toplevel()
        img_window.title("Generated Music Score")

        tk_img = ImageTk.PhotoImage(img)
        label = tk.Label(img_window, image=tk_img)
        label.image = tk_img  # keep a reference!
        label.pack()

        status_label.config(text="Score image generated.")
    except Exception as e:
        status_label.config(text="Error generating score.")
        print("Error:", e)

# GUI setup
root = tk.Tk()
root.title("MIDI Recorder and Markov Melody Generator")
end_with_cadence = tk.BooleanVar(value=False)

pygame.mixer.init()

def play_midi():
    if MIDI_FILE:
        try:
            pygame.mixer.music.load(MIDI_FILE)
            pygame.mixer.music.play()
        except Exception as e:
            print("Error playing MIDI file:", e)
    else:
        print("No MIDI file generated yet.")

# -----------------------------
# Create LEFT and RIGHT frames
# -----------------------------
left_frame = tk.Frame(root, padx=20, pady=20)
left_frame.pack(side="left", fill="both", expand=True)

right_frame = tk.Frame(root, padx=20, pady=20)
right_frame.pack(side="right", fill="both", expand=True)

# -----------------------------
# LEFT: Recording & Playback
# -----------------------------
header2 = tk.Label(left_frame, text="Recording & Melody Panel", font=("Calibri", 14))
header2.pack(pady=(0,10))

start_button = tk.Button(left_frame, text="Start Recording", command=start_recording,
                         font=("Calibri", 14), bg="#4CAF50", fg="white", padx=20, pady=10)
start_button.pack(pady=10)

stop_button = tk.Button(left_frame, text="Stop Recording", command=stop_recording,
                        font=("Calibri", 14), bg="#f44336", fg="white", padx=20, pady=10)
stop_button.pack(pady=10)

status_label = tk.Label(left_frame, text="Connect your MIDI device and press record.", font=("Calibri", 12))
status_label.pack(pady=10)

play_button = tk.Button(left_frame, text="Play Markov-Melody MIDI", command=play_midi,
                        font=("Calibri", 14), bg="#4CAF50", fg="white", padx=20, pady=10)
play_button.pack(pady=10)

score_button = tk.Button(left_frame, text="Generate Score Screenshot", command=generate_score_image,
                         font=("Calibri", 14), bg="#2196F3", fg="white", padx=20, pady=10)
score_button.pack(pady=10)

info_label = tk.Label(left_frame, text="Here is a melody based on your original, created using a Markov model.",
                      font=("Calibri", 12))
info_label.pack(pady=10)

# -----------------------------
# RIGHT: Control Panel
# -----------------------------
header = tk.Label(right_frame, text="Control Panel", font=("Calibri", 14))
header.pack(pady=(0, 10))

p_value = tk.Label(right_frame, text="Randomness: Slide to increase variation.", font=("Calibri", 12))
p_value.pack()
w = tk.Scale(right_frame, from_=0, to=100, orient=tk.HORIZONTAL)
w.pack(pady=10)

start_note_text = tk.Label(right_frame, text="Select a starting note")
start_note_text.pack()
start_note_options = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
selected_start_note = tk.StringVar(value=start_note_options[0])
dropdown = tk.OptionMenu(right_frame, selected_start_note, *start_note_options)
dropdown.pack(pady=10)

cadence_checkbox = tk.Checkbutton(right_frame, text="End in Perfect Cadence (V–I)",
                                  variable=end_with_cadence, font=("Calibri", 12))
cadence_checkbox.pack(pady=10)

length_label = tk.Label(right_frame, text="Number of notes in generated melody (2–16)")
length_label.pack()
melody_length = tk.IntVar(value=16)
length_slider = tk.Scale(right_frame, from_=2, to=16, variable=melody_length, orient=tk.HORIZONTAL)
length_slider.pack(pady=10)

direction_label = tk.Label(right_frame, text="Direction Bias (-100 = down, 0 = neutral, +100 = up)")
direction_label.pack()
direction_bias = tk.IntVar(value=0)
direction_slider = tk.Scale(right_frame, from_=-100, to=100, variable=direction_bias, orient=tk.HORIZONTAL)
direction_slider.pack(pady=10)

scale_label = tk.Label(right_frame, text="Choose scale (key)")
scale_label.pack()
available_scales = ["No Scale", "C Major", "D Major", "E Major", "F Major", "G Major", "A Major", "B Major"]
selected_scale = tk.StringVar(value=available_scales[0])
scale_dropdown = tk.OptionMenu(right_frame, selected_scale, *available_scales)
scale_dropdown.pack(pady=10)

# -----------------------------
# MIDI thread & mainloop
# -----------------------------
threading.Thread(target=handle_midi, daemon=True).start()
root.mainloop()

# Set MuseScore path
us = environment.UserSettings()
us['musicxmlPath'] = r"C:\Program Files\MuseScore 3\bin\MuseScore3.exe"
us['musescoreDirectPNGPath'] = r"C:\Program Files\MuseScore 3\bin\MuseScore3.exe"

def generate_score_image():
    try:
        if not os.path.exists("markov_recorded_output.mid"):
            status_label.config(text="No Markov MIDI found.")
            return

        score = converter.parse("markov_recorded_output.mid")
        png_path = score.write('musicxml.png')

        img = Image.open(png_path)

        max_width, max_height = 800, 600
        img.thumbnail((max_width, max_height), Image.Resampling.LANCZOS)

        img_window = tk.Toplevel()
        img_window.title("Generated Music Score")

        tk_img = ImageTk.PhotoImage(img)
        label = tk.Label(img_window, image=tk_img)
        label.image = tk_img  # keep a reference!
        label.pack()

        status_label.config(text="Score image generated.")
    except Exception as e:
        status_label.config(text="Error generating score.")
        print("Error:", e)

# GUI setup
root = tk.Tk()
root.title("MIDI Recorder and Markov Melody Generator")
end_with_cadence = tk.BooleanVar(value=False)

pygame.mixer.init()

def play_midi():
    if MIDI_FILE:
        try:
            pygame.mixer.music.load(MIDI_FILE)
            pygame.mixer.music.play()
        except Exception as e:
            print("Error playing MIDI file:", e)
    else:
        print("No MIDI file generated yet.")

# -----------------------------
# Create LEFT and RIGHT frames
# -----------------------------
left_frame = tk.Frame(root, padx=20, pady=20)
left_frame.pack(side="left", fill="both", expand=True)

right_frame = tk.Frame(root, padx=20, pady=20)
right_frame.pack(side="right", fill="both", expand=True)

# -----------------------------
# LEFT: Recording & Playback
# -----------------------------
header2 = tk.Label(left_frame, text="Recording & Melody Panel", font=("Calibri", 14))
header2.pack(pady=(0,10))

start_button = tk.Button(left_frame, text="Start Recording", command=start_recording,
                         font=("Calibri", 14), bg="#4CAF50", fg="white", padx=20, pady=10)
start_button.pack(pady=10)

stop_button = tk.Button(left_frame, text="Stop Recording", command=stop_recording,
                        font=("Calibri", 14), bg="#f44336", fg="white", padx=20, pady=10)
stop_button.pack(pady=10)

play_button = tk.Button(left_frame, text="Replay Recording", command=play_midi,
                        font=("Calibri", 14), bg="#4CAF50", fg="white", padx=20, pady=10)
play_button.pack(pady=10)

status_label = tk.Label(left_frame, text="Connect your MIDI device and press record.", font=("Calibri", 12))
status_label.pack(pady=10)

play_button = tk.Button(left_frame, text="Play Markov-Melody MIDI", command=play_midi,
                        font=("Calibri", 14), bg="#4CAF50", fg="white", padx=20, pady=10)
play_button.pack(pady=10)

score_button = tk.Button(left_frame, text="Generate Score Screenshot", command=generate_score_image,
                         font=("Calibri", 14), bg="#2196F3", fg="white", padx=20, pady=10)
score_button.pack(pady=10)


info_label = tk.Label(left_frame, text="Here is a melody based on your original, created using a Markov model.",
                      font=("Calibri", 12))
info_label.pack(pady=10)

# -----------------------------
# RIGHT: Control Panel
# -----------------------------
header = tk.Label(right_frame, text="Control Panel", font=("Calibri", 14))
header.pack(pady=(0, 10))

p_value = tk.Label(right_frame, text="Randomness: Slide to increase variation.", font=("Calibri", 12))
p_value.pack()
w = tk.Scale(right_frame, from_=0, to=100, orient=tk.HORIZONTAL)
w.pack(pady=10)

start_note_text = tk.Label(right_frame, text="Select a starting note")
start_note_text.pack()
start_note_options = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
selected_start_note = tk.StringVar(value=start_note_options[0])
dropdown = tk.OptionMenu(right_frame, selected_start_note, *start_note_options)
dropdown.pack(pady=10)

cadence_checkbox = tk.Checkbutton(right_frame, text="End in Perfect Cadence (V–I)",
                                  variable=end_with_cadence, font=("Calibri", 12))
cadence_checkbox.pack(pady=10)

length_label = tk.Label(right_frame, text="Number of notes in generated melody (2–16)")
length_label.pack()
melody_length = tk.IntVar(value=16)
length_slider = tk.Scale(right_frame, from_=2, to=16, variable=melody_length, orient=tk.HORIZONTAL)
length_slider.pack(pady=10)

direction_label = tk.Label(right_frame, text="Direction Bias (-100 = down, 0 = neutral, +100 = up)")
direction_label.pack()
direction_bias = tk.IntVar(value=0)
direction_slider = tk.Scale(right_frame, from_=-100, to=100, variable=direction_bias, orient=tk.HORIZONTAL)
direction_slider.pack(pady=10)

scale_label = tk.Label(right_frame, text="Choose scale (key)")
scale_label.pack()
available_scales = ["No Scale", "C Major", "D Major", "E Major", "F Major", "G Major", "A Major", "B Major"]
selected_scale = tk.StringVar(value=available_scales[0])
scale_dropdown = tk.OptionMenu(right_frame, selected_scale, *available_scales)
scale_dropdown.pack(pady=10)

# -----------------------------
# MIDI thread & mainloop
# -----------------------------
threading.Thread(target=handle_midi, daemon=True).start()
root.mainloop()
