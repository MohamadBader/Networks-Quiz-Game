# client.py

import socket
import threading
import tkinter as tk
from tkinter import messagebox

import json
import struct
from typing import Any, Dict

def send_msg(sock: socket.socket, msg: Dict[str, Any]) -> None:
    data = json.dumps(msg).encode("utf-8")
    header = struct.pack("!I", len(data))
    sock.sendall(header + data)

def _recv_exact(sock: socket.socket, n: int) -> bytes:
    buf = b""
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise ConnectionError("Socket closed")
        buf += chunk
    return buf

def recv_msg(sock: socket.socket) -> Dict[str, Any]:
    header = _recv_exact(sock, 4)
    (length,) = struct.unpack("!I", header)
    data = _recv_exact(sock, length)
    return json.loads(data.decode("utf-8"))

class QuizClient:
    def __init__(self, master: tk.Tk):
        self.master = master
        master.title("SUquid Quiz Client")

        master.grid_columnconfigure(index=list(range(6)), weight=1)
        master.grid_rowconfigure(index=list(range(8)), weight=1)

        self.sock: socket.socket | None = None
        self.is_connected = False
        self.recv_thread: threading.Thread | None = None

        self.current_qid = None

        self.create_widgets()
        self.master.protocol("WM_DELETE_WINDOW", self.on_closing)  

    def create_widgets(self):
        # Connection frame
        conn = tk.Frame(self.master)
        conn.grid(row=0, column=0, columnspan=6, padx=10, pady=10, sticky="NWSE")
        conn.grid_columnconfigure(index=list(range(6)), weight=1)

        tk.Label(conn, text="IP:").grid(row=0, column=0, sticky="E")
        self.ip_entry = tk.Entry(conn)
        self.ip_entry.grid(row=0, column=1, sticky="EW")
        self.ip_entry.insert(0, "127.0.0.1")

        tk.Label(conn, text="Port:").grid(row=0, column=2, sticky="E")
        self.port_entry = tk.Entry(conn)
        self.port_entry.grid(row=0, column=3, sticky="EW")

        tk.Label(conn, text="Name:").grid(row=0, column=4, sticky="E")
        self.name_entry = tk.Entry(conn)
        self.name_entry.grid(row=0, column=5, sticky="EW")

        self.connect_btn = tk.Button(self.master, text="Connect", command=self.toggle_connection)
        self.connect_btn.grid(row=1, column=0, columnspan=6, padx=10, sticky="EW")

        # Log box
        tk.Label(self.master, text="Client Log:").grid(row=2, column=0, columnspan=6, sticky="W", padx=10)
        self.log_box = tk.Listbox(self.master)
        self.log_box.grid(row=3, column=0, columnspan=6, padx=10, pady=10, sticky="NWSE")

        # Question display
        self.q_label = tk.Label(self.master, text="(No question yet)", wraplength=600, justify="left")
        self.q_label.grid(row=4, column=0, columnspan=6, padx=10, sticky="W")

        # Radio answers (A/B/C)
        self.choice_var = tk.StringVar(value="A")  
        ans = tk.LabelFrame(self.master, text="Choose an answer (A/B/C)")
        ans.grid(row=5, column=0, columnspan=6, padx=10, pady=5, sticky="NWSE")
        ans.grid_columnconfigure(index=list(range(3)), weight=1)

        self.rbA = tk.Radiobutton(ans, text="A", variable=self.choice_var, value="A")
        self.rbB = tk.Radiobutton(ans, text="B", variable=self.choice_var, value="B")
        self.rbC = tk.Radiobutton(ans, text="C", variable=self.choice_var, value="C")
        self.rbA.grid(row=0, column=0, sticky="W")
        self.rbB.grid(row=0, column=1, sticky="W")
        self.rbC.grid(row=0, column=2, sticky="W")

        self.submit_btn = tk.Button(self.master, text="Submit Answer", command=self.submit_answer)
        self.submit_btn.grid(row=6, column=0, columnspan=6, padx=10, pady=5, sticky="EW")
        self.submit_btn.config(state=tk.DISABLED)

        # Scoreboard display
        tk.Label(self.master, text="Scoreboard:").grid(row=7, column=0, columnspan=6, sticky="W", padx=10)
        self.score_text = tk.Text(self.master, height=6, state=tk.DISABLED)
        self.score_text.grid(row=8, column=0, columnspan=6, padx=10, pady=10, sticky="NWSE")

        # Allow pressing Enter to submit (optional convenience)
        self.master.bind("<Return>", self.submit_answer_event) 

    def log(self, msg: str):
        self.log_box.insert(tk.END, msg)
        self.log_box.yview(tk.END)

    def set_scoreboard(self, scores: dict):
        self.score_text.config(state=tk.NORMAL)
        self.score_text.delete("1.0", tk.END)
        for n, s in sorted(scores.items(), key=lambda x: (-x[1], x[0].lower())):
            self.score_text.insert(tk.END, f"- {n}: {s}\n")
        self.score_text.config(state=tk.DISABLED)

    def toggle_connection(self):
        if self.is_connected:
            self.disconnect()
        else:
            self.connect()

    def connect(self):
        ip = self.ip_entry.get().strip()
        port_str = self.port_entry.get().strip()
        name = self.name_entry.get().strip()

        if not ip or not port_str or not name:
            messagebox.showerror("Error", "IP, Port, and Name are required.")
            return

        try:
            port = int(port_str)
            self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            self.sock.connect((ip, port))
            self.is_connected = True

            # JOIN handshake
            send_msg(self.sock, {"type": "JOIN", "name": name})
            reply = recv_msg(self.sock)
            if reply.get("type") != "JOIN_OK":
                reason = reply.get("reason", "Unknown error")
                raise RuntimeError(reason)

            self.log(f"--- Connected to {ip}:{port} as '{name}' ---")
            self.connect_btn.config(text="Disconnect")
            # Keeping submit button disabled until GAME_START is received
            self.submit_btn.config(state=tk.DISABLED)

            self.recv_thread = threading.Thread(target=self.recv_loop, daemon=True)
            self.recv_thread.start()  

        except Exception as e:
            error_msg = f"Could not connect: {e}"
            messagebox.showerror("Connection Error", error_msg)
            self.log(error_msg)
            self.is_connected = False
            if self.sock:
                try:
                    self.sock.close()
                except:
                    pass
                self.sock = None

    def disconnect(self):
        if not self.is_connected:
            return
        self.is_connected = False
        try:
            if self.sock:
                send_msg(self.sock, {"type": "DISCONNECT"})
        except:
            pass
        try:
            if self.sock:
                self.sock.close()
        except:
            pass
        self.sock = None
        self.connect_btn.config(text="Connect")
        self.submit_btn.config(state=tk.DISABLED)
        # Clear question display
        self.q_label.config(text="(No question yet)")
        self.log("--- Disconnected ---")

    def recv_loop(self):
        while self.is_connected and self.sock:
            try:
                msg = recv_msg(self.sock)
                self.master.after(0, self.handle_msg_gui_thread, msg)
            except Exception:
                self.master.after(0, lambda: self.log("Connection lost."))
                self.master.after(0, self.disconnect)
                break

    def handle_msg_gui_thread(self, msg: dict):
        t = msg.get("type")

        if t == "INFO":
            self.log(msg.get("text", ""))
        elif t == "PLAYER_LEFT":
            self.log(f"'{msg.get('name')}' left the game.")
        elif t == "GAME_START":
            self.log("=== Game started ===")
            self.submit_btn.config(state=tk.NORMAL)
        elif t == "QUESTION":
            self.current_qid = msg.get("qid")
            qtext = msg.get("question", "")
            A = msg.get("A", "")
            B = msg.get("B", "")
            C = msg.get("C", "")
            self.q_label.config(text=f"[Q{self.current_qid}] {qtext}\nA) {A}\nB) {B}\nC) {C}")
            self.log(f"Received Q{self.current_qid}")
        elif t == "RESULT_PERSONAL":
            qid = msg.get("qid")
            your = msg.get("your_choice")
            correct = msg.get("correct")
            earned = msg.get("earned")
            is_corr = msg.get("is_correct")
            first = msg.get("first_correct")
            self.log(f"[Q{qid}] Your answer: {your} | Correct: {correct} | {'Correct' if is_corr else 'Wrong'} | +{earned} | FirstCorrect={first}")
            self.set_scoreboard(msg.get("scores", {}))
        elif t == "SCOREBOARD":
            self.set_scoreboard(msg.get("scores", {}))
        elif t == "GAME_OVER":
            self.log("=== GAME OVER === Final Ranking:")
            ranking = msg.get("ranking", [])
            for rank, name, score in ranking:
                self.log(f"Rank {rank}: {name} ({score})")
            self.submit_btn.config(state=tk.DISABLED)
        else:
            self.log(f"Unknown message: {msg}")

    def submit_answer_event(self, event):
        self.submit_answer()

    def submit_answer(self):
        if not (self.is_connected and self.sock):
            return
        choice = self.choice_var.get().strip().upper()
        if choice not in ("A", "B", "C"):
            return
        try:
            send_msg(self.sock, {"type": "ANSWER", "choice": choice})
            self.log(f"Sent answer: {choice}")
        except Exception:
            self.disconnect()

    def on_closing(self):
        if self.is_connected:
            self.disconnect()
        self.master.destroy()

if __name__ == "__main__":
    root = tk.Tk()
    app = QuizClient(root)
    root.mainloop()
