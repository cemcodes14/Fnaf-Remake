import tkinter as tk
import random
import time
import threading

try:
    import winsound
except ImportError:
    winsound = None

# --- GAME TUNING CONSTANTS ---
TICK_MS = 1000
TICKS_PER_HOUR = 45
MOVE_INTERVAL_TICKS = 4

# Power & Resource Rates
BASE_POWER_DRAIN = 0.14
FLASHLIGHT_DRAIN = 1.6
FLASHLIGHT_CLICK_DRAIN = 0.6  # Prevents free sub-second flashlight spam
O2_DRAIN_RATE = 3.2  # ~31.2 seconds from 100% to 0%
O2_RECOVER_RATE = 3.5
OXY_DOOR_POWER_PENALTY = 4.0
BUDDY_POWER_DRAIN = 0.35  # Extra drain while Buddy.exe adware popup is open

# AI & Sabotage Tuning
BONNY_AGGRESSION_BONUS = 2
CHICK_AGGRESSION_BONUS = 1
OXY_ROLL_MAX = 22
CROCKY_ROLL_MAX = 22
SABOTAGE_ROLL_MAX = 28
BUDDY_ROLL_MAX = 35
GEN_OUTAGE_ROLL_MAX = 120        # was 34: ~4-6% per roll at night 5 instead of ~15-20%
GEN_OUTAGE_COOLDOWN_TICKS = 60   # no new outage for 60 s after the generator is restored
GEN_WIND_REQUIRED_SEC = 3.5
SABOTAGE_DEADLINE_TICKS = 14
STARE_REQUIRED_TICKS = 4
CODE_LOCK_TICKS = 7  # One game tick = 1 second, so 7 ticks = 7 seconds to enter the code

# Camera names
VENT_CAM = "VENT CAM"
POWER_CAM = "POWER CAM"
AUDIO_LURE_COOLDOWN_TICKS = 15  # 15 s between lures (one tick = 1 s)
STANDARD_CAMS = [
    "CAM 1A - Stage",
    "CAM 1B - Dining Area",
    "CAM 1C - Pirate Cove",
    "CAM 2A - Left Hall",
    "CAM 2B - Left Corner",
    "CAM 3 - Supply Closet",
    "CAM 4A - Right Hall",
    "CAM 4B - Right Corner",
]
LEFT_DOOR = "LEFT DOOR"
RIGHT_DOOR = "RIGHT DOOR"
ROOM_ADJACENCY = {
    "CAM 1A - Stage": ["CAM 1B - Dining Area", "CAM 1C - Pirate Cove"],
    "CAM 1B - Dining Area": ["CAM 1A - Stage", "CAM 2A - Left Hall", "CAM 4A - Right Hall", "CAM 3 - Supply Closet"],
    "CAM 1C - Pirate Cove": ["CAM 1A - Stage"],
    "CAM 2A - Left Hall": ["CAM 1B - Dining Area", "CAM 2B - Left Corner"],
    "CAM 2B - Left Corner": ["CAM 2A - Left Hall", LEFT_DOOR],
    "CAM 3 - Supply Closet": ["CAM 1B - Dining Area"],
    "CAM 4A - Right Hall": ["CAM 1B - Dining Area", "CAM 4B - Right Corner"],
    "CAM 4B - Right Corner": ["CAM 4A - Right Hall", RIGHT_DOOR],
}
CAM_MAP_POS = {
    "CAM 1C - Pirate Cove": (60, 28),
    "CAM 1A - Stage": (220, 28),
    "CAM 1B - Dining Area": (220, 78),
    "CAM 3 - Supply Closet": (370, 78),
    "CAM 2A - Left Hall": (100, 128),
    "CAM 4A - Right Hall": (340, 128),
    "CAM 2B - Left Corner": (100, 178),
    "CAM 4B - Right Corner": (340, 178),
    LEFT_DOOR: (100, 216),
    RIGHT_DOOR: (340, 216),
}


class Animatronic:
    def __init__(self, name, path, aggression_bonus, door_side):
        self.name = name
        self.path = path
        self.aggression_bonus = aggression_bonus
        self.door_side = door_side
        self.location = path[0]

    def reset(self):
        self.location = self.path[0]

    def step(self, aggression, doors_sealed):
        """Advances along path. Returns 'JUMPSCARE', 'DOOR_ARRIVE', 'DOOR_BLOCKED', or None."""
        if random.randint(1, 20) > aggression + self.aggression_bonus:
            return None
        idx = self.path.index(self.location)
        if idx < len(self.path) - 1:
            self.location = self.path[idx + 1]
            if self.location == self.path[-1]:
                return "DOOR_ARRIVE"
        elif self.location == self.path[-1]:
            if doors_sealed[self.door_side]:
                self.location = self.path[1]  # Retreats back to Dining Area
                return "DOOR_BLOCKED"
            else:
                return "JUMPSCARE"
        return None


class FNAF1RemakeGame:
    def __init__(self, root):
        self.root = root
        self.root.title("FNAF 1 REMAKE - Desktop Edition")
        self.root.geometry("980x680")
        self.root.configure(bg="#0a0a0c")
        self.root.resizable(False, False)

        # Core State & Timers
        self.running = False
        self.loop_id = None
        self.wind_loop_id = None
        self.next_tick_time = 0.0
        self.night = 1
        self.hour = 0
        self.time_ticks = 0

        # Resources & Office Controls
        self.power = 100.0
        self.flashlight_power = 100.0
        self.oxygen = 100.0
        self.doors_sealed = {"LEFT": False, "RIGHT": False}
        self.lights_on = {"LEFT": False, "RIGHT": False}
        self.vent_closed = False
        self.cam_open = False
        self.current_cam = "CAM 1A - Stage"

        # Temporary Generator Outage State
        self.temp_power_out = False
        self.winding_gen = False
        self.gen_wind_progress = 0.0

        # Generator outage cooldown (ticks left before another outage can roll)
        self.gen_outage_cooldown = 0

        # Sensor memory: which animatronic the player has seen with the flashlight at each door
        self.sighted = {"LEFT": None, "RIGHT": None}

        # Hallway canvases are hidden while the monitor is open
        self.hallways_visible = True

        # Status Banner with TTL
        self.status_banner = ""
        self.banner_timer = 0

        # Cameras
        self.cameras = [
            "CAM 1A - Stage",
            "CAM 1B - Dining Area",
            "CAM 1C - Pirate Cove",
            "CAM 2A - Left Hall",
            "CAM 2B - Left Corner",
            "CAM 3 - Supply Closet",
            "CAM 4A - Right Hall",
            "CAM 4B - Right Corner",
            VENT_CAM,
            POWER_CAM,
        ]

        # Animatronics
        self.bonny = Animatronic(
            "BONNY",
            [
                "CAM 1A - Stage",
                "CAM 1B - Dining Area",
                "CAM 2A - Left Hall",
                "CAM 2B - Left Corner",
                "LEFT DOOR",
            ],
            aggression_bonus=BONNY_AGGRESSION_BONUS,
            door_side="LEFT",
        )
        self.chick = Animatronic(
            "CHICK",
            [
                "CAM 1A - Stage",
                "CAM 1B - Dining Area",
                "CAM 4A - Right Hall",
                "CAM 4B - Right Corner",
                "RIGHT DOOR",
            ],
            aggression_bonus=CHICK_AGGRESSION_BONUS,
            door_side="RIGHT",
        )
        self.oxy_stage = 0  # 0: hidden, 1: peeking, 2: ready, 3: dashing
        self.crocky_stage = 0  # 0: deep vent, 1: mid vent, 2: office grate

        # Unified Sabotage State Dict & Buddy Adware Window
        self.sabotage = None
        self.buddy_popup = None

        # Dynamic widgets inside event_frame
        self.code_lbl = None
        self.timer_lbl = None
        self.stare_canvas = None

        self.root.bind("<Escape>", lambda e: self.abort_to_menu())
        # Keyboard shortcuts exclusively for the system lock keypad (1-9 & Numpad 1-9)
        for digit in range(1, 10):
            d_str = str(digit)
            self.root.bind(d_str, lambda e, d=d_str: self._on_code_key(d))
            self.root.bind(f"<KP_{d_str}>", lambda e, d=d_str: self._on_code_key(d))

        self.build_menu()
    def _play_sound(self, cue):
        """Plays non-blocking audio cues via winsound on Windows (safe no-op elsewhere)."""
        if winsound is None:
            return
        patterns = {
            "FOOTSTEP": [(180, 70), (140, 90)],
            "KNOCK": [(120, 90), (100, 110)],
            "VENT": [(420, 55), (360, 55), (440, 70)],
            "BUDDY": [(660, 70), (880, 90)],
            "LOCK": [(240, 100), (180, 140)],
            "STARE": [(150, 180)],
            "GEN_DOWN": [(220, 110), (160, 130), (110, 180)],
            "GEN_UP": [(330, 80), (440, 80), (660, 120)],
            "WIND": [(300, 35)],
            "CLICK": [(520, 30)],
            "LURE": [(500, 70), (500, 70)],
            "JUMPSCARE": [(110, 140), (95, 180), (80, 260)],
        }
        seq = patterns.get(cue, [])
        if not seq:
            return

        def _worker():
            for freq, dur in seq:
                try:
                    winsound.Beep(freq, dur)
                except RuntimeError:
                    break

        threading.Thread(target=_worker, daemon=True).start()

    def _style_button(self, btn, base_bg, hover_bg, active_bg):
        """Adds responsive hover and active states to any button."""
        btn.configure(
            bg=base_bg,
            activebackground=active_bg,
            activeforeground="#ffffff",
            relief="raised",
            bd=2,
            cursor="hand2",
        )
        btn.bind("<Enter>", lambda e, b=btn, c=hover_bg: b.configure(bg=c))
        btn.bind("<Leave>", lambda e, b=btn, c=base_bg: b.configure(bg=c))
        return btn

    def _on_code_key(self, digit):
        """Keyboard handler active ONLY when the CODE system lock is up."""
        if self.running and self._locked():
            self.press_code_digit(digit)

    def cancel_loop(self):
        if self.loop_id is not None:
            self.root.after_cancel(self.loop_id)
            self.loop_id = None
        if self.wind_loop_id is not None:
            self.root.after_cancel(self.wind_loop_id)
            self.wind_loop_id = None
        self.winding_gen = False

    def close_buddy_popup(self):
        if self.buddy_popup is not None:
            try:
                self.buddy_popup.destroy()
            except tk.TclError:
                pass
            self.buddy_popup = None

    def abort_to_menu(self):
        if self.running:
            self.running = False
            self.cancel_loop()
            self.close_buddy_popup()
            self.build_menu()

    def set_banner(self, text, duration=4):
        self.status_banner = text
        self.banner_timer = duration

    def _locked(self):
        """True while the system lock is up. Only the keypad works during it."""
        return self.sabotage is not None and self.sabotage["type"] == "CODE"

    def _controls_disabled(self):
        """True when office hardware (doors, lights, vent) cannot be operated."""
        return self.power <= 0 or self.temp_power_out or self._locked()

    def clear_screen(self):
        for widget in self.root.winfo_children():
            widget.destroy()

    def build_menu(self):
        self.cancel_loop()
        self.close_buddy_popup()
        self.clear_screen()

        frame = tk.Frame(self.root, bg="#0a0a0c")
        frame.pack(expand=True, fill="both")

        tk.Label(
            frame,
            text="FNAF 1 REMAKE",
            font=("Courier", 38, "bold"),
            fg="#ff3333",
            bg="#0a0a0c",
        ).pack(pady=(90, 5))

        tk.Label(
            frame,
            text="100% REAL NOT RANSOMWARE EDITION // GENERATOR UPDATE",
            font=("Courier", 11),
            fg="#888888",
            bg="#0a0a0c",
        ).pack(pady=(0, 40))

        for n in range(1, 6):
            btn = tk.Button(
                frame,
                text=f"START NIGHT {n}",
                font=("Courier", 14, "bold"),
                width=22,
                fg="#ffffff",
                command=lambda lvl=n: self.start_night(lvl),
            )
            self._style_button(btn, "#1a1a22", "#2d2d3b", "#ff3333")
            btn.pack(pady=6)

    def start_night(self, night_num):
        self.cancel_loop()
        self.close_buddy_popup()
        self.night = night_num
        self.running = True
        self.hour = 0
        self.time_ticks = 0
        self.power = 100.0
        self.flashlight_power = 100.0
        self.oxygen = 100.0
        self.doors_sealed = {"LEFT": False, "RIGHT": False}
        self.lights_on = {"LEFT": False, "RIGHT": False}
        self.vent_closed = False
        self.cam_open = False
        self.current_cam = "CAM 1A - Stage"
        self.temp_power_out = False
        self.winding_gen = False
        self.gen_wind_progress = 0.0
        self.gen_outage_cooldown = 0
        self.lure_cooldown = 0
        self.sighted = {"LEFT": None, "RIGHT": None}
        self.status_banner = ""
        self.banner_timer = 0
        self.bonny.reset()
        self.chick.reset()
        self.oxy_stage = 0
        self.crocky_stage = 0
        self.sabotage = None

        self.build_game_ui()
        self.next_tick_time = time.monotonic() + 1.0
        self.loop_id = self.root.after(TICK_MS, self.game_loop)

    def build_game_ui(self):
        self.clear_screen()

        # Top HUD
        hud = tk.Frame(self.root, bg="#111116", height=45)
        hud.pack(fill="x")

        self.lbl_time = tk.Label(
            hud, text="12 AM | NIGHT 1", font=("Courier", 13, "bold"), fg="#ffffff", bg="#111116"
        )
        self.lbl_time.pack(side="left", padx=15, pady=8)

        self.lbl_usage = tk.Label(
            hud, text="USAGE: |", font=("Courier", 13, "bold"), fg="#44ff44", bg="#111116"
        )
        self.lbl_usage.pack(side="right", padx=12, pady=8)

        self.lbl_power = tk.Label(
            hud, text="POWER: 100%", font=("Courier", 13, "bold"), fg="#44ff44", bg="#111116"
        )
        self.lbl_power.pack(side="right", padx=12, pady=8)

        self.lbl_flashlight = tk.Label(
            hud, text="FLASHLIGHT: 100%", font=("Courier", 13, "bold"), fg="#ffee55", bg="#111116"
        )
        self.lbl_flashlight.pack(side="right", padx=12, pady=8)

        self.lbl_oxygen = tk.Label(
            hud, text="O2: 100%", font=("Courier", 13, "bold"), fg="#55ccff", bg="#111116"
        )
        self.lbl_oxygen.pack(side="right", padx=12, pady=8)

        # Main Viewport
        self.viewport = tk.Frame(self.root, bg="#16161d")
        self.viewport.pack(expand=True, fill="both", padx=12, pady=8)

        self.hall_canvases = {
            "LEFT": self._create_hall_canvas("left"),
            "RIGHT": self._create_hall_canvas("right"),
        }
        self.hallways_visible = True

        # Center Office / Monitor View
        self.center_frame = tk.Frame(self.viewport, bg="#0d0d12", relief="sunken", bd=3)
        self.center_frame.pack(side="left", expand=True, fill="both", padx=6, pady=6)

        self.screen_title = tk.Label(
            self.center_frame,
            text="SECURITY OFFICE",
            font=("Courier", 16, "bold"),
            fg="#00ffcc",
            bg="#0d0d12",
        )
        self.screen_title.pack(pady=(10, 4))

        self.vent_status_lbl = tk.Label(
            self.center_frame,
            text="[ OVERHEAD VENT: OPEN ]",
            font=("Courier", 11, "bold"),
            fg="#55ccff",
            bg="#0d0d12",
        )
        self.vent_status_lbl.pack(pady=(0, 6))

        self.screen_feed = tk.Label(
            self.center_frame,
            text="All quiet in the office...",
            font=("Courier", 12),
            fg="#e0e0e0",
            bg="#0d0d12",
            wraplength=440,
            justify="center",
        )
        self.screen_feed.pack(expand=True)

        self.event_frame = tk.Frame(self.center_frame, bg="#0d0d12")
        self.event_frame.pack(pady=8)

        self.cam_btn_frame = tk.Frame(self.center_frame, bg="#0d0d12")

        self.cam_map = tk.Canvas(self.cam_btn_frame, width=440, height=232, bg="#0d0d12", highlightthickness=0)
        self.cam_map.grid(row=0, column=0, columnspan=5, pady=(0, 4))
        drawn_edges = set()
        for cam, neighbours in ROOM_ADJACENCY.items():
            for other in neighbours:
                edge = frozenset((cam, other))
                if edge in drawn_edges:
                    continue
                drawn_edges.add(edge)
                x1, y1 = CAM_MAP_POS[cam]
                x2, y2 = CAM_MAP_POS[other]
                self.cam_map.create_line(x1, y1, x2, y2, fill="#3a3a4a", width=3)
        for room, (x, y) in CAM_MAP_POS.items():
            if room not in STANDARD_CAMS:
                self.cam_map.create_text(x, y, text=room, fill="#666677", font=("Courier", 8, "bold"))

        self.cam_buttons = {}
        for cam in STANDARD_CAMS:
            x, y = CAM_MAP_POS[cam]
            btn = self._make_cam_button(self.cam_map, cam)
            self.cam_map.create_window(x, y, window=btn)
            self.cam_buttons[cam] = btn

        for col, cam in ((0, VENT_CAM), (2, POWER_CAM)):
            btn = self._make_cam_button(self.cam_btn_frame, cam)
            btn.grid(row=1, column=col, columnspan=2, padx=3, pady=3)
            self.cam_buttons[cam] = btn

        # Vent seal button lives on the VENT CAM screen only
        self.vent_cam_btn = tk.Button(
            self.cam_btn_frame,
            text="[ SEAL VENT ]",
            font=("Courier", 11, "bold"),
            width=24,
            fg="#55ccff",
            command=self.toggle_vent,
        )
        self._style_button(self.vent_cam_btn, "#1a2c3d", "#27435c", "#3b668c")
        self.vent_cam_btn.grid(row=2, column=0, columnspan=5, pady=(8, 0))
        self.vent_cam_btn.grid_remove()

        # Audio lure lives on every standard camera
        self.lure_btn = tk.Button(
            self.cam_btn_frame,
            text="[ PLAY AUDIO LURE ]",
            font=("Courier", 10, "bold"),
            width=38,
            fg="#ff88ff",
            command=self.press_audio_lure,
        )
        self._style_button(self.lure_btn, "#2a1a33", "#3d2549", "#5c3a73")
        self.lure_btn.grid(row=3, column=0, columnspan=5, pady=(8, 0))
        self.lure_btn.grid_remove()

        # Generator wind button lives on the POWER CAM screen only
        self.gen_wind_btn = tk.Button(
            self.cam_btn_frame,
            text="[ HOLD TO WIND GENERATOR (0.0 / 3.5s) ]",
            font=("Courier", 10, "bold"),
            width=38,
            fg="#ffdd44",
        )
        self._style_button(self.gen_wind_btn, "#33260d", "#4d3914", "#805e1f")
        self.gen_wind_btn.bind("<ButtonPress-1>", lambda e: self.set_winding(True))
        self.gen_wind_btn.bind("<ButtonRelease-1>", lambda e: self.set_winding(False))
        self.gen_wind_btn.bind("<Leave>", lambda e: self.set_winding(False))
        self.gen_wind_btn.grid(row=4, column=0, columnspan=5, pady=(8, 0))
        self.gen_wind_btn.grid_remove()

        # Bottom Controls
        controls = tk.Frame(self.root, bg="#111116", height=85)
        controls.pack(fill="x", padx=12, pady=(0, 10))

        l_ctrl = tk.Frame(controls, bg="#111116")
        l_ctrl.pack(side="left", padx=25)
        l_door_btn = tk.Button(
            l_ctrl,
            text="LEFT DOOR",
            font=("Courier", 12, "bold"),
            width=15,
            height=2,
            fg="#ffffff",
            command=lambda: self.toggle_door("LEFT"),
        )
        self._style_button(l_door_btn, "#331111", "#521b1b", "#882222")
        l_door_btn.pack(pady=4)

        c_ctrl = tk.Frame(controls, bg="#111116")
        c_ctrl.pack(side="left", expand=True)
        mon_btn = tk.Button(
            c_ctrl,
            text="[ TOGGLE MONITOR ]",
            font=("Courier", 13, "bold"),
            width=22,
            fg="#00ffcc",
            command=self.toggle_monitor,
        )
        self._style_button(mon_btn, "#1b3b36", "#285750", "#3a7d73")
        mon_btn.pack(pady=2)

        r_ctrl = tk.Frame(controls, bg="#111116")
        r_ctrl.pack(side="right", padx=25)
        r_door_btn = tk.Button(
            r_ctrl,
            text="RIGHT DOOR",
            font=("Courier", 12, "bold"),
            width=15,
            height=2,
            fg="#ffffff",
            command=lambda: self.toggle_door("RIGHT"),
        )
        self._style_button(r_door_btn, "#331111", "#521b1b", "#882222")
        r_door_btn.pack(pady=4)

        self.refresh_ui()
    def _create_hall_canvas(self, pack_side):
        side_key = pack_side.upper()
        canvas = tk.Canvas(
            self.viewport,
            width=210,
            height=470,
            bg="#060608",
            highlightthickness=2,
            highlightbackground="#2b2b36",
            cursor="hand2",
        )
        canvas.pack(side=pack_side, fill="y", padx=6, pady=6)
        canvas.bind("<ButtonPress-1>", lambda e, s=side_key: self.set_flashlight(s, True))
        canvas.bind("<ButtonRelease-1>", lambda e, s=side_key: self.set_flashlight(s, False))
        canvas.bind("<Leave>", lambda e, s=side_key: self.set_flashlight(s, False))
        return canvas

    def set_hallways_visible(self, visible):
        if visible == self.hallways_visible:
            return
        left = self.hall_canvases["LEFT"]
        right = self.hall_canvases["RIGHT"]
        if visible:
            left.pack(side="left", fill="y", padx=6, pady=6, before=self.center_frame)
            right.pack(side="right", fill="y", padx=6, pady=6, after=self.center_frame)
        else:
            left.pack_forget()
            right.pack_forget()
        self.hallways_visible = visible

    def _animatronic_at_door(self, side):
        bot = self.bonny if side == "LEFT" else self.chick
        return bot if bot.location == bot.path[-1] else None

    def _update_sightings(self):
        """Remember an animatronic only if the flashlight was on it at the door."""
        for side in ("LEFT", "RIGHT"):
            bot = self._animatronic_at_door(side)
            if bot is None:
                self.sighted[side] = None
            elif self.lights_on[side]:
                self.sighted[side] = bot.name

    def _draw_flashlight_beam(self, canvas, flicker):
        """Layered light that fades from a warm hotspot to the edges, with dust drifting in it."""
        cx, cy = 105, 220
        # Lit hallway walls sit around #3a372d, so the outer ring is slightly brighter than the walls
        outer = (0x40, 0x3b, 0x2d)
        inner = (0x40, 0x39, 0x27) if flicker else (0x6e, 0x63, 0x40)
        steps = 9
        for i in range(steps):
            t = i / (steps - 1)  # 0 = outermost ring, 1 = hotspot
            rgb = tuple(round(o + (k - o) * t) for o, k in zip(outer, inner))
            col = "#%02x%02x%02x" % rgb
            rx = 120 - t * 80
            ry = rx * 1.6
            canvas.create_oval(cx - rx, cy - ry, cx + rx, cy + ry, fill=col, outline="")
        for _ in range(10):
            dx = random.uniform(-70, 70)
            dy = random.uniform(-90, 90)
            r = random.choice((1, 1, 2))
            canvas.create_oval(cx + dx - r, cy + dy - r, cx + dx + r, cy + dy + r, fill="#7a7254", outline="")

    def draw_hallway(self, side):
        canvas = self.hall_canvases[side]
        canvas.delete("all")
        w, h = 210, 470
        is_lit = self.lights_on[side]
        door_closed = self.doors_sealed[side]
        door_bot = self._animatronic_at_door(side)
        animatronic_here = door_bot is not None

        # Unlit hall is nearly black. A lit hall is warm and occasionally flickers.
        if is_lit:
            bg_col, wall_col, floor_col, trim_col = "#1a1915", "#3a372d", "#2c291f", "#5c5747"
            deep_bg = "#2b2820"
            flicker = random.random() < 0.08
        else:
            bg_col, wall_col, floor_col, trim_col = "#050507", "#0c0c10", "#09090c", "#15151c"
            deep_bg = "#030304"
            flicker = False

        canvas.configure(bg=bg_col)

        # Ceiling, side walls and floor in perspective
        canvas.create_polygon(0, 0, w, 0, 165, 75, 45, 75, fill=bg_col, outline=trim_col)
        canvas.create_polygon(0, 0, 45, 75, 45, 365, 0, h, fill=wall_col, outline=trim_col)
        canvas.create_polygon(w, 0, 165, 75, 165, 365, w, h, fill=wall_col, outline=trim_col)
        canvas.create_polygon(0, h, 45, 365, 165, 365, w, h, fill=floor_col, outline=trim_col)

        # Floor tile rows and seams converging on the far doorway
        for row in range(1, 5):
            t = row / 5.0
            y_line = int(365 + (h - 365) * t)
            canvas.create_line(int(45 * (1 - t)), y_line, int(165 + (w - 165) * t), y_line, fill=trim_col)
        canvas.create_line(0, h, 70, 365, fill=trim_col)
        canvas.create_line(w, h, 140, 365, fill=trim_col)

        # Baseboards along both walls
        canvas.create_line(0, h - 6, 45, 362, fill=trim_col, width=3)
        canvas.create_line(w, h - 6, 165, 362, fill=trim_col, width=3)

        # The corridor runs past the doorway to a far wall, so the light has distance to fall off across
        canvas.create_polygon(45, 75, 165, 75, 135, 115, 75, 115, fill=wall_col, outline=trim_col)
        canvas.create_polygon(45, 75, 75, 115, 75, 325, 45, 365, fill=wall_col, outline=trim_col)
        canvas.create_polygon(165, 75, 135, 115, 135, 325, 165, 365, fill=wall_col, outline=trim_col)
        canvas.create_polygon(45, 365, 75, 325, 135, 325, 165, 365, fill=floor_col, outline=trim_col)
        canvas.create_rectangle(75, 115, 135, 325, fill=deep_bg, outline=trim_col, width=2)
        lamp_col = "#5a5440" if is_lit else "#101014"
        canvas.create_rectangle(95, 118, 115, 122, fill=lamp_col, outline="")

        if is_lit:
            self._draw_flashlight_beam(canvas, flicker)
            # Redraw the corridor edges over the light so the depth stays readable
            for seg in ((45, 75, 75, 115), (165, 75, 135, 115), (75, 115, 75, 325),
                        (135, 115, 135, 325), (45, 365, 75, 325), (165, 365, 135, 325)):
                canvas.create_line(*seg, fill=trim_col, width=2)

        if is_lit and animatronic_here:
            sil = "#030304"
            if side == "LEFT":
                canvas.create_polygon(78, 128, 70, 78, 86, 82, 92, 128, fill=sil, outline="")
                canvas.create_polygon(118, 128, 124, 82, 140, 78, 132, 128, fill=sil, outline="")
                canvas.create_oval(74, 122, 136, 182, fill=sil, outline="")
                canvas.create_polygon(54, 365, 62, 195, 84, 180, 126, 180, 148, 195, 156, 365, fill=sil, outline="")
            else:
                canvas.create_polygon(96, 125, 105, 96, 114, 125, fill=sil, outline="")
                canvas.create_oval(73, 120, 137, 184, fill=sil, outline="")
                canvas.create_polygon(62, 150, 76, 143, 76, 162, fill=sil, outline="")
                canvas.create_polygon(50, 365, 58, 195, 82, 182, 128, 182, 152, 195, 160, 365, fill=sil, outline="")

        if door_closed:
            canvas.create_rectangle(38, 68, 172, 372, fill="#2b2e36", outline="#5c6270", width=3)
            for bar_y in range(95, 360, 45):
                canvas.create_line(42, bar_y, 168, bar_y, fill="#191b20", width=4)
            canvas.create_rectangle(40, 348, 170, 370, fill="#8a6d1b", outline="")
            canvas.create_text(w // 2, 215, text="DOOR SEALED", fill="#ff5555", font=("Courier", 12, "bold"))

            # Sensor only reports an animatronic the player has seen with the flashlight
            detected = door_bot is not None and self.sighted[side] == door_bot.name
            sensor_bg = "#2a0808" if detected else "#082412"
            sensor_border = "#ff3333" if detected else "#33ff77"
            sensor_txt = "ANIMATRONIC DETECTED" if detected else "NO MOTION DETECTED"
            canvas.create_rectangle(36, 38, 174, 68, fill=sensor_bg, outline=sensor_border, width=2)
            canvas.create_text(
                w // 2, 53, text=sensor_txt, fill=sensor_border, font=("Courier", 8, "bold"), justify="center"
            )
        else:
            canvas.create_rectangle(36, 38, 174, 68, fill="#09090d", outline="#242430", width=1)
            canvas.create_text(
                w // 2, 53, text="[ SENSOR OFFLINE ]", fill="#444455", font=("Courier", 7, "bold"), justify="center"
            )

        canvas.create_text(
            w // 2, 18, text=f"{side} HALLWAY", fill="#ffffff" if is_lit else "#777788", font=("Courier", 11, "bold")
        )

        if self.temp_power_out or self.power <= 0:
            prompt_txt, prompt_col = "POWER OFFLINE", "#ff4444"
        elif self.flashlight_power <= 0:
            prompt_txt, prompt_col = "FLASHLIGHT DEAD", "#ff4444"
        elif is_lit:
            prompt_txt, prompt_col = "[ FLASHLIGHT ON ]", "#ffee55"
        elif door_closed:
            prompt_txt, prompt_col = "DOOR SEALED\nNO LIGHT", "#777788"
        else:
            prompt_txt, prompt_col = "CLICK & HOLD HALL FOR FLASHLIGHT", "#888899"

        canvas.create_text(
            w // 2, h - 32, text=prompt_txt, fill=prompt_col, font=("Courier", 9, "bold"), justify="center"
        )

    def set_flashlight(self, side, state):
        if not self.running or self.cam_open or self._controls_disabled() or (state and self.flashlight_power <= 0):
            self.lights_on = {"LEFT": False, "RIGHT": False}
            self.refresh_ui()
            return

        # A sealed door can't be lit. Any earlier sighting is kept by the sensor.
        if state and self.doors_sealed[side]:
            self.lights_on[side] = False
            self.refresh_ui()
            return

        was_on = self.lights_on[side]
        self.lights_on[side] = state
        if state:
            other = "RIGHT" if side == "LEFT" else "LEFT"
            self.lights_on[other] = False
            if not was_on:
                self.flashlight_power = max(0.0, self.flashlight_power - FLASHLIGHT_CLICK_DRAIN)
                self._play_sound("CLICK")
                if self.flashlight_power <= 0:
                    self.lights_on[side] = False
        self.refresh_ui()

    def toggle_door(self, side):
        if not self.running or self._controls_disabled():
            return
        self.doors_sealed[side] = not self.doors_sealed[side]
        if self.doors_sealed[side]:
            self.lights_on[side] = False  # Closing the door switches its light off
        self._play_sound("CLICK")
        self.refresh_ui()

    def toggle_vent(self):
        if not self.running or self._controls_disabled():
            return
        if not (self.cam_open and self.current_cam == VENT_CAM):
            self.set_banner("The vent can only be sealed from the VENT CAM.")
            self.refresh_ui()
            return
        self.vent_closed = not self.vent_closed
        self._play_sound("VENT")
        self.refresh_ui()

    def toggle_monitor(self):
        # Monitor can still be opened during a temporary generator outage so player can reach POWER CAM
        if not self.running or self.power <= 0 or self._locked():
            return
        self.cam_open = not self.cam_open
        if self.cam_open:
            self.lights_on = {"LEFT": False, "RIGHT": False}
        else:
            self.set_winding(False)
        self._play_sound("CLICK")
        self.refresh_ui()

    def select_camera(self, cam_name):
        if not self.cam_open or self._locked():
            return
        if cam_name != POWER_CAM:
            self.set_winding(False)
        self.current_cam = cam_name
        self._play_sound("CLICK")
        if (
            not self.temp_power_out
            and self.sabotage
            and self.sabotage["type"] == "HIDE_SEEK"
            and cam_name == self.sabotage["hide_cam"]
        ):
            self.sabotage = None
            self.clear_event_ui()
            self.set_banner("FOUND HIM! Fun Bear is back in the office...")
        self.refresh_ui()

    def set_winding(self, active):
        if not active or not self.running or not self.temp_power_out or not self.cam_open or self.current_cam != POWER_CAM:
            self.winding_gen = False
            if self.wind_loop_id is not None:
                self.root.after_cancel(self.wind_loop_id)
                self.wind_loop_id = None
            if self.running:
                self.refresh_ui()
            return

        if not self.winding_gen:
            self.winding_gen = True
            self._wind_step()

    def _wind_step(self):
        if not self.running or not self.winding_gen or not self.temp_power_out or not self.cam_open or self.current_cam != POWER_CAM:
            self.winding_gen = False
            self.wind_loop_id = None
            return

        self.gen_wind_progress = min(GEN_WIND_REQUIRED_SEC, self.gen_wind_progress + 0.1)
        if int(round(self.gen_wind_progress * 10)) % 5 == 0:
            self._play_sound("WIND")

        if self.gen_wind_progress >= GEN_WIND_REQUIRED_SEC:
            self.temp_power_out = False
            self.winding_gen = False
            self.gen_wind_progress = 0.0
            self.wind_loop_id = None
            self.gen_outage_cooldown = GEN_OUTAGE_COOLDOWN_TICKS
            self._play_sound("GEN_UP")
            self.set_banner("GENERATOR RESTORED! Office systems back online!")
            self.refresh_ui()
            return

        self.refresh_ui()
        self.wind_loop_id = self.root.after(100, self._wind_step)
    def _make_cam_button(self, parent, cam):
        code, _, desc = cam.partition(" - ")
        label = f"{code}\n{desc}" if desc else code
        btn = tk.Button(
            parent,
            text=label,
            font=("Courier", 8, "bold"),
            width=12,
            fg="#ffffff",
            command=lambda c=cam: self.select_camera(c),
        )
        self._style_button(btn, "#22222c", "#353546", "#00aa88")
        return btn

    def _highlight_cam_buttons(self):
        for cam, btn in self.cam_buttons.items():
            if cam == self.current_cam:
                btn.configure(bg="#00aa88", fg="#000000")
            else:
                btn.configure(bg="#22222c", fg="#ffffff")

    def _update_monitor_widgets(self):
        self._highlight_cam_buttons()
        if not (self.cam_open and self.current_cam in STANDARD_CAMS):
            self.lure_btn.grid_remove()
            return
        if self.lure_cooldown > 0:
            label = f"[ LURE RECHARGING ({self.lure_cooldown}s) ]"
        else:
            label = "[ PLAY AUDIO LURE ]"
        disabled = self._controls_disabled() or self.lure_cooldown > 0
        self.lure_btn.config(text=label, state="disabled" if disabled else "normal")
        self.lure_btn.grid()

    def press_audio_lure(self):
        if not self.running or not self.cam_open or self._controls_disabled():
            return
        if self.current_cam not in STANDARD_CAMS or self.lure_cooldown > 0:
            return
        self.lure_cooldown = AUDIO_LURE_COOLDOWN_TICKS
        self._play_sound("LURE")
        pulled = []
        for bot in (self.bonny, self.chick):
            if bot.location not in ROOM_ADJACENCY[self.current_cam]:
                continue
            idx = bot.path.index(bot.location)
            if idx > 0:
                bot.location = bot.path[idx - 1]
                pulled.append(bot.name.title())
        if pulled:
            self.set_banner(f"AUDIO LURE: {' & '.join(pulled)} pulled back toward {self.current_cam}!")
        else:
            self.set_banner("AUDIO LURE: nothing answered from the nearby rooms.")
        self.refresh_ui()

    def clear_event_ui(self):
        for w in self.event_frame.winfo_children():
            w.destroy()
        self.code_lbl = None
        self.timer_lbl = None
        self.stare_canvas = None

    def _draw_funbear_stare(self):
        """Renders Fun Bear's silhouette and glowing eyes while the player stares him down."""
        if self.stare_canvas is None:
            return
        try:
            self.stare_canvas.delete("all")
        except tk.TclError:
            self.stare_canvas = None
            return

        w, h = 210, 120
        remaining = self.sabotage["stare_timer"] if self.sabotage else 0
        eye_col = "#ff3300" if self.cam_open else ("#ffaa00" if remaining > 1 else "#664400")

        self.stare_canvas.create_oval(58, 12, 84, 38, fill="#181512", outline="#362e26", width=2)
        self.stare_canvas.create_oval(126, 12, 152, 38, fill="#181512", outline="#362e26", width=2)
        self.stare_canvas.create_oval(65, 22, 145, 92, fill="#141210", outline="#362e26", width=2)
        self.stare_canvas.create_polygon(42, h, 56, 86, 154, 86, 168, h, fill="#110f0d", outline="#2b241e")
        self.stare_canvas.create_oval(82, 46, 98, 60, fill=eye_col, outline="")
        self.stare_canvas.create_oval(112, 46, 128, 60, fill=eye_col, outline="")
        self.stare_canvas.create_oval(88, 51, 92, 55, fill="#ffffff", outline="")
        self.stare_canvas.create_oval(118, 51, 122, 55, fill="#ffffff", outline="")
        self.stare_canvas.create_arc(84, 62, 126, 84, start=190, extent=160, style="arc", outline="#5c4d3c", width=2)

    def trigger_temp_power_outage(self):
        if self.temp_power_out or self.power <= 0:
            return
        self.temp_power_out = True
        self.gen_wind_progress = 0.0
        self.winding_gen = False
        # Nothing works during the temporary outage: doors open, lights off, vent opens
        self.doors_sealed = {"LEFT": False, "RIGHT": False}
        self.lights_on = {"LEFT": False, "RIGHT": False}
        self.vent_closed = False
        self._play_sound("GEN_DOWN")
        self.set_banner("TEMPORARY POWER OUTAGE! GO TO POWER CAM & WIND GENERATOR!", duration=6)

    def trigger_funbear_sabotage(self):
        if self.sabotage is not None or self.temp_power_out:
            return
        choice = random.choice(["STARE", "HIDE_SEEK", "CODE"])
        self.clear_event_ui()

        if choice == "STARE":
            self.sabotage = {"type": "STARE", "deadline": SABOTAGE_DEADLINE_TICKS, "stare_timer": STARE_REQUIRED_TICKS}
            self._play_sound("STARE")
            stare_msg = (
                "⚠ FUN BEAR IS IN YOUR OFFICE! DROP MONITOR & STARE AT HIM!"
                if self.cam_open
                else "⚠ FUN BEAR IS IN YOUR OFFICE! DON'T OPEN THE MONITOR!"
            )
            tk.Label(
                self.event_frame,
                text=stare_msg,
                font=("Courier", 10, "bold"),
                fg="#ffaa00",
                bg="#0d0d12",
                wraplength=400,
            ).pack(pady=(0, 4))
            self.stare_canvas = tk.Canvas(
                self.event_frame,
                width=210,
                height=120,
                bg="#070709",
                highlightthickness=1,
                highlightbackground="#443311",
            )
            self.stare_canvas.pack()
            self._draw_funbear_stare()
        elif choice == "HIDE_SEEK":
            hide_candidates = [c for c in self.cameras if c != POWER_CAM]
            self.sabotage = {"type": "HIDE_SEEK", "deadline": SABOTAGE_DEADLINE_TICKS, "hide_cam": random.choice(hide_candidates)}
            self._play_sound("STARE")
            tk.Label(
                self.event_frame,
                text="HAHAHA! FUN BEAR IS HIDING! FIND HIM ON THE CAMERAS!",
                font=("Courier", 11, "bold"),
                fg="#ff55ff",
                bg="#0d0d12",
            ).pack()
        elif choice == "CODE":
            code = "".join(str(random.randint(1, 9)) for _ in range(4))
            self.sabotage = {"type": "CODE", "deadline": CODE_LOCK_TICKS, "secret_code": code, "entered_code": ""}
            self._play_sound("LOCK")
            self.lights_on = {"LEFT": False, "RIGHT": False}
            tk.Label(
                self.event_frame,
                text=f"SYSTEM LOCK! ENTER CODE: {code} (KEYS 1-9 OR CLICK)",
                font=("Courier", 11, "bold"),
                fg="#ff3333",
                bg="#0d0d12",
            ).pack(pady=4)
            tk.Label(
                self.event_frame,
                text="LIGHTS, DOORS, MONITOR & VENT LOCKED",
                font=("Courier", 9, "bold"),
                fg="#ffaa00",
                bg="#0d0d12",
            ).pack()
            self.timer_lbl = tk.Label(
                self.event_frame,
                text=f"LOCK ENDS IN {CODE_LOCK_TICKS}s",
                font=("Courier", 10, "bold"),
                fg="#ff3333",
                bg="#0d0d12",
            )
            self.timer_lbl.pack()
            self.code_lbl = tk.Label(self.event_frame, text="INPUT: ____", font=("Courier", 12), fg="#ffffff", bg="#0d0d12")
            self.code_lbl.pack()
            pad = tk.Frame(self.event_frame, bg="#0d0d12")
            pad.pack(pady=4)
            for num in range(1, 10):
                key_btn = tk.Button(
                    pad,
                    text=str(num),
                    width=4,
                    font=("Courier", 10, "bold"),
                    fg="#ffffff",
                    command=lambda d=str(num): self.press_code_digit(d),
                )
                self._style_button(key_btn, "#22222e", "#39394d", "#ff3333")
                key_btn.grid(row=(num - 1) // 3, column=(num - 1) % 3, padx=2, pady=2)

    def press_code_digit(self, digit):
        if not self.sabotage or self.sabotage["type"] != "CODE":
            return
        self._play_sound("CLICK")
        self.sabotage["entered_code"] += digit
        entered = self.sabotage["entered_code"]
        if self.code_lbl is not None:
            self.code_lbl.config(text=f"INPUT: {entered.ljust(4, '_')}")
        if len(entered) == 4:
            if entered == self.sabotage["secret_code"]:
                self.sabotage = None
                self.clear_event_ui()
                self.refresh_ui()
            else:
                self.trigger_jumpscare("FUN BEAR (WRONG CODE!)")

    def _update_lock_timer(self):
        if self._locked() and self.timer_lbl is not None:
            try:
                self.timer_lbl.config(text=f"LOCK ENDS IN {self.sabotage['deadline']}s")
            except tk.TclError:
                self.timer_lbl = None

    def trigger_buddy_popup(self):
        if self.buddy_popup is not None:
            return
        self._play_sound("BUDDY")
        popup = tk.Toplevel(self.root)
        popup.title("Buddy.exe - Totally Safe!")
        popup.geometry("330x160")
        popup.configure(bg="#1c1c28")
        popup.attributes("-topmost", True)
        self.buddy_popup = popup

        tk.Label(
            popup,
            text="HI! I'M BUDDY! I'M MINING CRYPTO ON YOUR GENERATOR! (-0.35% POWER/SEC UNTIL CLOSED)",
            font=("Courier", 9, "bold"),
            fg="#00ff88",
            bg="#1c1c28",
            wraplength=300,
        ).pack(pady=16)

        popup.protocol("WM_DELETE_WINDOW", self.close_buddy_popup)
        dismiss_btn = tk.Button(popup, text="DISMISS POPUP", font=("Courier", 9, "bold"), fg="#ffffff", command=self.close_buddy_popup)
        self._style_button(dismiss_btn, "#aa2222", "#ff3333", "#ff6666")
        dismiss_btn.pack()

    def move_animatronics(self):
        aggression = self.night + (self.hour // 2)

        for bot in (self.bonny, self.chick):
            result = bot.step(aggression, self.doors_sealed)
            if result == "JUMPSCARE":
                self.trigger_jumpscare(bot.name)
                return
            elif result == "DOOR_ARRIVE":
                self._play_sound("FOOTSTEP")
            elif result == "DOOR_BLOCKED":
                self._play_sound("KNOCK")

        if not self.temp_power_out and self.cam_open and self.current_cam == "CAM 1C - Pirate Cove":
            if self.oxy_stage > 0 and random.randint(1, 2) == 1:
                self.oxy_stage -= 1
        elif random.randint(1, OXY_ROLL_MAX) <= aggression:
            self.oxy_stage += 1
            if self.oxy_stage >= 4:
                if self.doors_sealed["LEFT"]:
                    self.power = max(0.0, self.power - OXY_DOOR_POWER_PENALTY)
                    self.oxy_stage = 0
                    self._play_sound("KNOCK")
                    self.set_banner("*BANG!* Oxy Pirate hit the left door & returned to his cove!")
                else:
                    self.trigger_jumpscare("OXY PIRATE")
                    return

        if random.randint(1, CROCKY_ROLL_MAX) <= aggression + 1:
            if self.crocky_stage < 2:
                self.crocky_stage += 1
                if self.crocky_stage == 2:
                    self._play_sound("VENT")
            elif self.vent_closed:
                self.crocky_stage = 0
                self._play_sound("KNOCK")
                self.set_banner("*CLANK!* Crocky bounced off the sealed vent!")
            else:
                self.trigger_jumpscare("CROCKY (FROM THE VENT)")
                return

        if (not self.temp_power_out and self.gen_outage_cooldown <= 0 and self.sabotage is None
                and random.randint(1, GEN_OUTAGE_ROLL_MAX) <= aggression):
            self.trigger_temp_power_outage()

        if not self.temp_power_out and self.sabotage is None and random.randint(1, SABOTAGE_ROLL_MAX) <= aggression:
            self.trigger_funbear_sabotage()

        if self.buddy_popup is None and random.randint(1, BUDDY_ROLL_MAX) <= aggression:
            self.trigger_buddy_popup()
    def refresh_ui(self):
        if not self.running:
            return

        self._update_sightings()
        self.set_hallways_visible(not self.cam_open)

        display_hr = 12 if self.hour == 0 else self.hour
        self.lbl_time.config(text=f"{display_hr} AM | NIGHT {self.night}")

        if self.temp_power_out:
            self.lbl_power.config(text="POWER: OUTAGE!", fg="#ff4444")
            self.lbl_usage.config(text="USAGE: OFFLINE")
        else:
            usage = (
                1
                + int(self.doors_sealed["LEFT"])
                + int(self.doors_sealed["RIGHT"])
                + int(self.cam_open)
                + int(self.buddy_popup is not None)
            )
            self.lbl_power.config(text=f"POWER: {int(self.power)}%", fg="#ff4444" if self.power <= 0 else "#44ff44")
            self.lbl_usage.config(text=f"USAGE: {'|' * usage if self.power > 0 else 'NONE'}")

        fl_color = "#ff4444" if (self.flashlight_power < 25 or self.temp_power_out) else "#ffee55"
        self.lbl_flashlight.config(text=f"FLASHLIGHT: {int(self.flashlight_power)}%", fg=fl_color)

        o2_color = "#ff4444" if self.oxygen < 30 else "#55ccff"
        self.lbl_oxygen.config(text=f"O2: {int(self.oxygen)}%", fg=o2_color)

        if self.vent_closed:
            self.vent_status_lbl.config(text="[ OVERHEAD VENT: SEALED (O2 DRAINING) ]", fg="#ffaa00")
        elif self.crocky_stage == 2:
            self.vent_status_lbl.config(text="[ ⚠ SCRATCHING IN OVERHEAD VENT! ⚠ ]", fg="#ff3333")
        else:
            self.vent_status_lbl.config(text="[ OVERHEAD VENT: OPEN ]", fg="#55ccff")

        self.draw_hallway("LEFT")
        self.draw_hallway("RIGHT")
        self._update_lock_timer()

        if self.sabotage and self.sabotage["type"] == "STARE":
            self._draw_funbear_stare()

        if self.cam_open:
            self.cam_btn_frame.pack(side="bottom", pady=8)
            self.screen_title.config(
                text=f"MONITOR // {self.current_cam}",
                fg="#ffaa00" if self.temp_power_out else "#44ff44",
            )

            if self.current_cam == VENT_CAM and not self.temp_power_out:
                self.vent_cam_btn.config(text="[ OPEN VENT ]" if self.vent_closed else "[ SEAL VENT ]")
                self.vent_cam_btn.grid()
            else:
                self.vent_cam_btn.grid_remove()

            if self.current_cam == POWER_CAM and self.temp_power_out:
                pct = int((self.gen_wind_progress / GEN_WIND_REQUIRED_SEC) * 100)
                self.gen_wind_btn.config(
                    text=f"[ HOLD TO WIND GENERATOR ({self.gen_wind_progress:.1f} / {GEN_WIND_REQUIRED_SEC:.1f}s | {pct}%) ]"
                )
                self.gen_wind_btn.grid()
            else:
                self.gen_wind_btn.grid_remove()

            if self.temp_power_out:
                if self.current_cam == POWER_CAM:
                    feed_text = "TEMPORARY POWER OUTAGE, WIND POWER GENERATOR"
                    if self.winding_gen:
                        feed_text += f"\n\nWINDING... {self.gen_wind_progress:.1f}s / {GEN_WIND_REQUIRED_SEC:.1f}s"
                    self.screen_feed.config(text=feed_text, fg="#ffdd44")
                else:
                    self.screen_feed.config(text="Camera disabled", fg="#ff4444")
            else:
                occupants = []
                if self.bonny.location == self.current_cam:
                    occupants.append("Bonny")
                if self.chick.location == self.current_cam:
                    occupants.append("Chick")
                if self.current_cam == "CAM 1A - Stage" and self.sabotage is None:
                    occupants.append("Fun Bear")
                if self.current_cam == "CAM 1C - Pirate Cove":
                    stages = [
                        "Curtains Closed (Oxy Pirate inside)",
                        "Oxy Pirate Peeking Out",
                        "Oxy Pirate Ready to Sprint!",
                        "IT'S ME - COVE EMPTY!",
                    ]
                    occupants.append(stages[min(self.oxy_stage, 3)])
                if self.current_cam == VENT_CAM:
                    vent_stages = [
                        "Vent Clear (Crocky far back)",
                        "Crocky crawling in the dark...",
                        "!! CROCKY AT OFFICE VENT GRATE !!",
                    ]
                    occupants.append(vent_stages[min(self.crocky_stage, 2)])
                if self.current_cam == POWER_CAM:
                    occupants.append("Backup Generator Online (100% Output)")

                feed_text = "DETECTED:\n" + (
                    "\n".join(f"- {o}" for o in occupants) if occupants else "- No movement detected."
                )
                if self.status_banner:
                    feed_text += f"\n\n{self.status_banner}"
                self.screen_feed.config(text=feed_text, fg="#e0e0e0")
        else:
            self.cam_btn_frame.pack_forget()
            self.screen_title.config(text="SECURITY OFFICE", fg="#00ffcc")
            if self.power <= 0:
                self.screen_feed.config(text="[ POWER OUTAGE ] Everything is dark...", fg="#ff4444")
            elif self.temp_power_out:
                self.screen_feed.config(
                    text="TEMPORARY POWER OUTAGE, WIND POWER GENERATOR\nOpen Monitor -> POWER CAM & hold the generator button for 3.5s!",
                    fg="#ff4444",
                )
            elif self.sabotage and self.sabotage["type"] == "STARE":
                self.screen_feed.config(
                    text=f"[ FUN BEAR IS STARING AT YOU ] Keep monitor down! ({self.sabotage['stare_timer']}s)",
                    fg="#ffaa00",
                )
            elif self._locked():
                self.screen_feed.config(
                    text="[ SYSTEM LOCKED ] Type keys 1-9 or click the keypad!",
                    fg="#ff3333",
                )
            elif self.status_banner:
                self.screen_feed.config(text=self.status_banner, fg="#ffdd55")
            else:
                self.screen_feed.config(
                    text="Click & hold inside either hallway to shine your flashlight. Seal the vent from the VENT CAM! (ESC: Quit)",
                    fg="#cccccc",
                )

        self._update_monitor_widgets()

    def trigger_jumpscare(self, killer):
        self.running = False
        self.cancel_loop()
        self.close_buddy_popup()
        self._play_sound("JUMPSCARE")
        self.clear_screen()

        frame = tk.Frame(self.root, bg="#4a0000")
        frame.pack(expand=True, fill="both")

        tk.Label(
            frame,
            text=f"JUMPSCARE! {killer} GOT YOU!",
            font=("Courier", 30, "bold"),
            fg="#ffffff",
            bg="#4a0000",
        ).pack(expand=True)

        back_btn = tk.Button(frame, text="BACK TO MENU", font=("Courier", 14, "bold"), fg="#ffffff", command=self.build_menu)
        self._style_button(back_btn, "#220000", "#3d0000", "#660000")
        back_btn.pack(pady=30)

    def trigger_win(self):
        self.running = False
        self.cancel_loop()
        self.close_buddy_popup()
        self.clear_screen()

        frame = tk.Frame(self.root, bg="#0a1f14")
        frame.pack(expand=True, fill="both")

        tk.Label(
            frame,
            text=f"6:00 AM NIGHT {self.night} COMPLETE!",
            font=("Courier", 34, "bold"),
            fg="#44ff88",
            bg="#0a1f14",
        ).pack(expand=True)

        cont_btn = tk.Button(frame, text="CONTINUE TO MENU", font=("Courier", 14, "bold"), fg="#ffffff", command=self.build_menu)
        self._style_button(cont_btn, "#123824", "#1c5436", "#2b7a50")
        cont_btn.pack(pady=30)

    def _schedule_next_tick(self):
        now = time.monotonic()
        self.next_tick_time += 1.0
        if now - self.next_tick_time > 1.0:
            self.next_tick_time = now + 1.0
        delay_ms = max(1, int((self.next_tick_time - now) * 1000))
        self.loop_id = self.root.after(delay_ms, self.game_loop)

    def game_loop(self):
        if not self.running:
            return

        self.time_ticks += 1
        if self.time_ticks % TICKS_PER_HOUR == 0:
            self.hour += 1
            if self.hour >= 6:
                self.trigger_win()
                return

        if self.banner_timer > 0:
            self.banner_timer -= 1
            if self.banner_timer == 0:
                self.status_banner = ""

        if self.power <= 0:
            self.power = 0.0
            self.temp_power_out = False
            self.doors_sealed = {"LEFT": False, "RIGHT": False}
            self.lights_on = {"LEFT": False, "RIGHT": False}
            self.vent_closed = False
            self.cam_open = False
            self.sabotage = None
            self.clear_event_ui()
            self.close_buddy_popup()
            if random.randint(1, 5) == 1:
                self.trigger_jumpscare("FUN BEAR (POWER OUTAGE)")
                return
            self.refresh_ui()
            self._schedule_next_tick()
            return

        if not self.temp_power_out:
            usage = 1 + int(self.doors_sealed["LEFT"]) + int(self.doors_sealed["RIGHT"]) + int(self.cam_open)
            drain = BASE_POWER_DRAIN * usage + (BUDDY_POWER_DRAIN if self.buddy_popup is not None else 0.0)
            self.power = max(0.0, self.power - drain)

        if any(self.lights_on.values()):
            self.flashlight_power = max(0.0, self.flashlight_power - FLASHLIGHT_DRAIN)
            if self.flashlight_power <= 0:
                self.lights_on = {"LEFT": False, "RIGHT": False}

        if self.vent_closed:
            self.oxygen -= O2_DRAIN_RATE
            if self.crocky_stage == 2 and (self.oxygen < 15.0 or random.randint(1, 3) == 1):
                self.crocky_stage = 0
                self._play_sound("KNOCK")
                self.set_banner("*CLANK!* Crocky left the vent! Reopen it to breathe!")
            if self.oxygen <= 0:
                self.oxygen = 0.0
                self.trigger_jumpscare("SUFFOCATION (VENT CLOSED TOO LONG)")
                return
        else:
            self.oxygen = min(100.0, self.oxygen + O2_RECOVER_RATE)

        if self.sabotage is not None:
            if self.sabotage["type"] == "STARE" and not self.cam_open:
                self.sabotage["stare_timer"] -= 1
                if self.sabotage["stare_timer"] <= 0:
                    self.sabotage = None
                    self.clear_event_ui()
            else:
                self.sabotage["deadline"] -= 1

        if self.sabotage is not None and self.sabotage["deadline"] <= 0:
            if self.sabotage["type"] == "CODE":
                self.trigger_jumpscare("FUN BEAR (LOCK TIMED OUT)")
            else:
                self.trigger_jumpscare("FUN BEAR (SABOTAGE FAILED)")
            return

        if self.gen_outage_cooldown > 0:
            self.gen_outage_cooldown -= 1

        if self.lure_cooldown > 0:
            self.lure_cooldown -= 1

        if self.time_ticks % MOVE_INTERVAL_TICKS == 0:
            self.move_animatronics()
            if not self.running:
                return

        self.refresh_ui()
        self._schedule_next_tick()


if __name__ == "__main__":
    root = tk.Tk()
    app = FNAF1RemakeGame(root)
    root.mainloop()
