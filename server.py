# server.py

import socket
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox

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

from dataclasses import dataclass

@dataclass
class Question:
    text: str
    A: str
    B: str
    C: str
    correct: str  # "A", "B", "C"

def load_questions(path: str) -> list[Question]:
    with open(path, "r", encoding="utf-8") as f:
        lines = [ln.rstrip("\n") for ln in f.readlines()]

    if len(lines) % 5 != 0:
        raise ValueError("Invalid question file: total lines must be multiple of 5")

    qs: list[Question] = []
    for i in range(0, len(lines), 5):
        q = Question(
            text=lines[i],
            A=lines[i+1],
            B=lines[i+2],
            C=lines[i+3],
            correct=lines[i+4].strip().upper(),
        )
        if q.correct not in ("A", "B", "C"):
            raise ValueError(f"Invalid correct answer in block {i//5}: {q.correct}")
        qs.append(q)
    return qs

class QuizServer:
    def __init__(self, master: tk.Tk):
        self.master = master
        master.title("SUquid Quiz Server")

        master.grid_columnconfigure(index=list(range(4)), weight=1)
        master.grid_rowconfigure(index=list(range(6)), weight=1)

        self.server_socket: socket.socket | None = None
        self.is_listening = False
        self.accept_thread: threading.Thread | None = None

        # GAME STATE
        self.game_running = False
        self.questions: list[Question] = []
        self.num_questions_target = 0
        self.current_q_index = 0

        # CLIENT STATE
        self.clients: dict[str, socket.socket] = {}
        self.scores: dict[str, int] = {}
        self.client_threads: dict[str, threading.Thread] = {}

        # For current question
        self.answers_current: dict[str, dict] = {}  # name -> {"choice": "A", "t": float}
        self.first_correct_name: str | None = None

        # Lock for shared dicts
        self.lock = threading.Lock() 
        # Lock to protect end_game from being run concurrently
        self._end_lock = threading.Lock()
        self._ended_already = False
        # Thread handle for the active game loop 
        self.game_thread: threading.Thread | None = None

        self.create_widgets()

    def create_widgets(self):
        # TOP SETTINGS FRAME
        top = tk.Frame(self.master)
        top.grid(row=0, column=0, columnspan=4, padx=10, pady=10, sticky="NWSE")
        top.grid_columnconfigure(index=list(range(8)), weight=1)

        tk.Label(top, text="Port:").grid(row=0, column=0, sticky="E")
        self.port_entry = tk.Entry(top)
        self.port_entry.grid(row=0, column=1, sticky="EW")

        self.listen_btn = tk.Button(top, text="Listen", command=self.toggle_listening)
        self.listen_btn.grid(row=0, column=2, sticky="EW", padx=5)

        tk.Label(top, text="Questions file:").grid(row=1, column=0, sticky="E")
        self.file_entry = tk.Entry(top)
        self.file_entry.grid(row=1, column=1, columnspan=4, sticky="EW")

        self.browse_btn = tk.Button(top, text="Browse", command=self.browse_file)
        self.browse_btn.grid(row=1, column=5, sticky="EW", padx=5)

        tk.Label(top, text="# Questions:").grid(row=2, column=0, sticky="E")
        self.count_entry = tk.Entry(top)
        self.count_entry.grid(row=2, column=1, sticky="EW")

        self.start_btn = tk.Button(top, text="Start Game", command=self.start_game)
        self.start_btn.grid(row=2, column=2, sticky="EW", padx=5)

        # LOG LISTBOX
        tk.Label(self.master, text="Server Log (everything must be visible here):").grid(
            row=1, column=0, columnspan=4, sticky="W", padx=10
        )
        self.log_box = tk.Listbox(self.master)
        self.log_box.grid(row=2, column=0, columnspan=4, padx=10, pady=10, sticky="NWSE")

        # SCOREBOARD TEXT
        tk.Label(self.master, text="Scoreboard:").grid(row=3, column=0, columnspan=4, sticky="W", padx=10)
        self.score_text = tk.Text(self.master, height=8, state=tk.DISABLED)
        self.score_text.grid(row=4, column=0, columnspan=4, padx=10, pady=10, sticky="NWSE")

        self.master.protocol("WM_DELETE_WINDOW", self.on_closing)

    def log(self, msg: str):
        self.log_box.insert(tk.END, msg)
        self.log_box.yview(tk.END)

    def set_scoreboard(self, text: str):
        self.score_text.config(state=tk.NORMAL)
        self.score_text.delete("1.0", tk.END)
        self.score_text.insert(tk.END, text)
        self.score_text.config(state=tk.DISABLED)

    def browse_file(self):
        path = filedialog.askopenfilename(title="Select Questions File", filetypes=[("Text files", "*.txt"), ("All files", "*.*")])
        if path:
            self.file_entry.delete(0, tk.END)
            self.file_entry.insert(0, path)

    def toggle_listening(self):
        if self.is_listening:
            self.stop_listening()
        else:
            self.start_listening()

    def start_listening(self):
        port_str = self.port_entry.get().strip()
        if not port_str:
            messagebox.showerror("Error", "Please enter a port number.")
            return
        try:
            port = int(port_str)
            self.server_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            self.server_socket.bind(("0.0.0.0", port))
            self.server_socket.listen(20)

            self.is_listening = True
            self.listen_btn.config(text="Stop Listening")
            self.log(f"--- Server listening on port {port} ---")

            self.accept_thread = threading.Thread(target=self.accept_loop, daemon=True)
            self.accept_thread.start() 

        except Exception as e:
            messagebox.showerror("Server Error", f"Could not start server: {e}")
            self.is_listening = False
            if self.server_socket:
                self.server_socket.close()
                self.server_socket = None

    def stop_listening(self):
        self.is_listening = False
        self.game_running = False

        with self.lock: 
            for name, sock in list(self.clients.items()):
                try:
                    sock.close()
                except:
                    pass
            self.clients.clear()
            self.scores.clear()

        if self.server_socket:
            try:
                self.server_socket.close()
            except:
                pass
            self.server_socket = None

        # Re-enable UI controls so admin can start a new game / start listening again
        try:
            self.start_btn.config(state=tk.NORMAL)
        except Exception:
            pass

        self.listen_btn.config(text="Listen")
        self.log("--- Server stopped ---")
        self.refresh_scoreboard()

    def accept_loop(self):
        while self.is_listening and self.server_socket:
            try:
                client_sock, addr = self.server_socket.accept()

                # If game already running, reject immediately
                if self.game_running:
                    send_msg(client_sock, {"type": "JOIN_ERR", "reason": "Game already started. Try later."})
                    client_sock.close()
                    self.log(f"Rejected {addr}: game already started.")
                    continue

                # Expect JOIN message
                msg = recv_msg(client_sock)
                if msg.get("type") != "JOIN":
                    send_msg(client_sock, {"type": "JOIN_ERR", "reason": "Invalid join protocol."})
                    client_sock.close()
                    self.log(f"Rejected {addr}: invalid JOIN protocol.")
                    continue

                name = str(msg.get("name", "")).strip()
                if not name:
                    send_msg(client_sock, {"type": "JOIN_ERR", "reason": "Empty username."})
                    client_sock.close()
                    self.log(f"Rejected {addr}: empty username.")
                    continue

                with self.lock:
                    if name in self.clients:
                        send_msg(client_sock, {"type": "JOIN_ERR", "reason": "Username already connected."})
                        client_sock.close()
                        self.log(f"Rejected {addr}: duplicate name '{name}'.")
                        continue

                    self.clients[name] = client_sock
                    self.scores.setdefault(name, 0)

                send_msg(client_sock, {"type": "JOIN_OK"})
                self.log(f"New connection from {addr[0]} as '{name}'")

                self.broadcast({"type": "INFO", "text": f"'{name}' joined."})
                self.refresh_scoreboard()

                t = threading.Thread(target=self.handle_client, args=(name, client_sock), daemon=True)
                t.start()
                with self.lock:
                    self.client_threads[name] = t

            except Exception as e:
                # accept loop can break when socket closes
                self.log(f"Accept loop stopped: {e}")
                break

    def handle_client(self, name: str, sock: socket.socket):
        try:
            while self.is_listening:
                msg = recv_msg(sock)
                t = msg.get("type")

                if t == "ANSWER":
                    self.handle_answer(name, msg)
                elif t == "DISCONNECT":
                    self.remove_client(name, reason="Client requested disconnect.")
                    break
                else:
                    self.log(f"Unknown message from '{name}': {msg}")

        except Exception:
            self.remove_client(name, reason="Socket disconnected / error.")

    def broadcast(self, msg: dict, remove_on_error: bool = True):
        # If `remove_on_error` is True (default), clients that fail during send are removed.
        # When sending the final GAME_OVER we set remove_on_error=False so we don't
        # modify client state while iterating and we maximize attempts to deliver the message.
        with self.lock:
            items = list(self.clients.items())

        for name, sock in items:
            try:
                send_msg(sock, msg)
            except Exception:
                self.log(f"Failed to send broadcast to '{name}'")
                if remove_on_error:
                    try:
                        self.remove_client(name, reason="Broadcast failed (socket error).")
                    except Exception:
                        pass

    def remove_client(self, name: str, reason: str):
        with self.lock:
            sock = self.clients.pop(name, None)
            if sock:
                try:
                    sock.close()
                except:
                    pass

            # If they were supposed to answer current question, treat as "no answer"
            if name in self.answers_current:
                self.answers_current.pop(name, None)

        self.log(f"'{name}' disconnected. Reason: {reason}")
        self.broadcast({"type": "PLAYER_LEFT", "name": name})
        self.refresh_scoreboard()

        # End-game condition: fewer than 2 players remain
        if self.game_running:
            with self.lock:
                remaining = len(self.clients)
            # If no players remain, end the game immediately (nothing left to answer)
            if remaining == 0:
                self.log("No players remain — ending game now.")
                try:
                    self.end_game()
                except Exception as e:
                    self.log(f"Error while ending game: {e}")
            elif remaining < 2:
                # if only one player remains, finish the latest question cleanly.
                self.log("Game will end after current question (fewer than 2 players remain).")

    def can_start_game(self) -> tuple[bool, str]:
        with self.lock:
            if len(self.clients) < 2:
                return False, "Need at least 2 connected clients."

        file_path = self.file_entry.get().strip()
        if not file_path:
            return False, "Please select a questions file."

        count_str = self.count_entry.get().strip()
        if not count_str:
            return False, "Please enter number of questions."

        try:
            count = int(count_str)
            if count <= 0:
                return False, "Question count must be positive."
        except:
            return False, "Invalid question count."

        try:
            qs = load_questions(file_path)
            if not qs:
                return False, "Question file is empty."
        except Exception as e:
            return False, f"Failed to open question file: {e}"

        return True, ""

    def start_game(self):
        ok, reason = self.can_start_game()
        if not ok:
            messagebox.showerror("Cannot Start", reason)
            self.log(f"Start Game failed: {reason}")
            return
        # Prevent starting if a game is already running
        if self.game_running:
            self.log("Start Game called but a game is already running.")
            return
        # Prevent starting if a previous game thread is still shutting down
        if self.game_thread and self.game_thread.is_alive():
            self.log("Cannot start a new game while previous game thread is still running.")
            return

        # Load params
        self.questions = load_questions(self.file_entry.get().strip())
        self.num_questions_target = int(self.count_entry.get().strip())
        self.current_q_index = 0

        self.game_running = True
        self.answers_current.clear()
        self.first_correct_name = None
        # allow end_game to run again at end
        with self._end_lock:
            self._ended_already = False
        self.start_btn.config(state=tk.DISABLED)
        self.log("=== GAME STARTED === (Server will not accept new clients now)")
        self.broadcast({"type": "GAME_START"})
        self.refresh_scoreboard()

        t = threading.Thread(target=self.game_loop, daemon=True)
        self.game_thread = t
        t.start()

    def refresh_scoreboard(self):
        with self.lock:
            scores_copy = dict(self.scores)
        text = "Current scores:\n"
        for n, s in sorted(scores_copy.items(), key=lambda x: (-x[1], x[0].lower())):
            text += f"- {n}: {s}\n"
        self.set_scoreboard(text)
        self.broadcast({"type": "SCOREBOARD", "scores": scores_copy})

    def game_loop(self):
        # register this thread as the active game thread
        self.game_thread = threading.current_thread()
        asked = 0
        while self.game_running and asked < self.num_questions_target:
            with self.lock:
                players = list(self.clients.keys())

            # End condition: fewer than 2 players
            if len(players) < 2:
                self.log("Ending game: fewer than 2 players remain.")
                break

            q = self.questions[self.current_q_index % len(self.questions)]
            qid = asked + 1
            self.current_q_index += 1
            asked += 1

            # Reset per-question
            with self.lock:
                self.answers_current = {}
                self.first_correct_name = None

            names_str = ", ".join(players)
            self.log(f"[Q{qid}] Broadcasting question [{q.text}] to {len(players)} players [{names_str}]")
            self.broadcast({
                "type": "QUESTION",
                "qid": qid,
                "question": q.text,
                "A": q.A, "B": q.B, "C": q.C
            })

            # Wait until all currently connected players answer
            while True:
                with self.lock:
                    now_players = list(self.clients.keys())
                    got = len(self.answers_current)
                    need = len(now_players)
                # If the game was ended elsewhere (e.g., remove_client called end_game), stop waiting
                if not self.game_running:
                    break

                if need < 2:
                    pass

                if got >= need and need > 0:
                    break
                time.sleep(0.05)

            # Score & notify. If the game was ended externally during waiting, skip scoring.
            if not self.game_running:
                break
            self.process_question_results(q, qid)
            self.refresh_scoreboard()

        # Run end-game logic, then clear active game thread when finished
        try:
            self.end_game()
        finally:
            # ensure the thread reference remains until end_game completes
            self.game_thread = None

    def handle_answer(self, name: str, msg: dict):
        if not self.game_running:
            return
        choice = str(msg.get("choice", "")).upper().strip()
        if choice not in ("A", "B", "C"):
            self.log(f"Ignored invalid answer from '{name}': {choice}")
            return

        with self.lock:
            # accept only first answer per question
            if name in self.answers_current:
                return
            self.answers_current[name] = {"choice": choice, "t": time.time()}

        self.log(f"Answer received from '{name}': {choice}")

    def process_question_results(self, q: Question, qid: int):
        with self.lock:
            players = list(self.clients.keys())
            answers = dict(self.answers_current)
            num_players = len(players)

        # Determine who is first correct
        correct_players = []
        for name, info in answers.items():
            if info["choice"] == q.correct:
                correct_players.append((name, info["t"]))
        correct_players.sort(key=lambda x: x[1])

        first_correct = correct_players[0][0] if correct_players else None

        # Apply scoring
        with self.lock:
            for name in players:
                info = answers.get(name)
                choice = info["choice"] if info else None
                earned = 0
                is_correct = (choice == q.correct)

                if is_correct:
                    earned += 1
                    if first_correct == name:
                        earned += (num_players - 1)  # bonus rule

                self.scores[name] = self.scores.get(name, 0) + earned

                # personalized message
                try:
                    sock = self.clients.get(name)
                    if sock:
                        send_msg(sock, {
                            "type": "RESULT_PERSONAL",
                            "qid": qid,
                            "your_choice": choice,
                            "correct": q.correct,
                            "is_correct": is_correct,
                            "earned": earned,
                            "scores": dict(self.scores),
                            "first_correct": first_correct
                        })
                except Exception:
                    pass

        self.log(f"[Q{qid}] Correct answer: {q.correct}. First correct: {first_correct}")

    def compute_ranking(self) -> list[tuple[int, str, int]]:
        # returns list of (rank, name, score) with tie skipping
        with self.lock:
            items = [(n, self.scores.get(n, 0)) for n in self.scores.keys()]

        items.sort(key=lambda x: (-x[1], x[0].lower()))
        ranking = []
        rank = 1
        i = 0
        while i < len(items):
            score_i = items[i][1]
            # group all ties
            j = i
            while j < len(items) and items[j][1] == score_i:
                j += 1
            # i..j-1 are tied
            for k in range(i, j):
                ranking.append((rank, items[k][0], items[k][1]))
            rank += (j - i)
            i = j
        return ranking

    def end_game(self):
        # Make end_game thread-safe: only one thread should execute end logic
        with self._end_lock:
            if self._ended_already:
                return
            self._ended_already = True

        if not self.game_running:
            # If game already marked stopped, still proceed to send rankings if any
            pass

        # mark game as stopped
        self.game_running = False
        ranking = self.compute_ranking()
        self.log("=== GAME OVER === Sending final rankings:")
        for rank, name, score in ranking:
            self.log(f"Rank {rank}: {name} ({score})")

        # Send GAME_OVER to all clients; do not remove clients on send error here
        self.broadcast({"type": "GAME_OVER", "ranking": ranking}, remove_on_error=False)

        # Give clients a short moment to receive/process the GAME_OVER message
        try:
            time.sleep(0.2)
        except Exception:
            pass

        # Close all client sockets (try graceful shutdown first) but keep server listening
        with self.lock:
            for name, sock in list(self.clients.items()):
                try:
                    try:
                        sock.shutdown(socket.SHUT_RDWR)
                    except Exception:
                        pass
                    sock.close()
                except:
                    pass
            self.clients.clear()
        
        # Reset per-game state so the next game starts fresh (but keep server log)
        with self.lock:
            self.scores.clear()
            self.client_threads.clear()
            self.answers_current.clear()

        self.num_questions_target = 0
        self.current_q_index = 0
        self.first_correct_name = None

        self.refresh_scoreboard()
        self.start_btn.config(state=tk.NORMAL)
        self.log("Server is ready for a new game (still listening).")

    def on_closing(self):
        try:
            if self.is_listening:
                self.stop_listening()
        finally:
            self.master.destroy()

if __name__ == "__main__":
    root = tk.Tk()
    app = QuizServer(root)
    root.mainloop()
