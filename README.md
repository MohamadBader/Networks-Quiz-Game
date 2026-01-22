# SUquid - Multiplayer Quiz Game

A competitive real-time quiz game where multiple players connect to a central server, 
answer trivia questions, and compete for the highest score.

## Features

- **Real-time Multiplayer**: Multiple players connect simultaneously to compete
- **Live Scoring**: Instant score updates with bonus points for first correct answers
- **Server-Client Architecture**: Built with Python sockets for reliable networking
- **GUI Interface**: User-friendly Tkinter interfaces for both server admin and clients
- **Flexible Question Management**: Load custom question sets from text files
- **Ranking System**: Automatic ranking with tie-break handling
- **Game Management**: Admin can control game start/stop and monitor all players

## Requirements

- Python 3.7+
- tkinter (usually included with Python)

## Installation

1. Clone this repository:
```bash
git clone https://github.com/yourusername/SUquid.git
cd SUquid/src
```

2. No external dependencies needed - uses only Python standard library!

## Usage

### Starting the Server

```bash
python server.py
```

1. Enter a port number (e.g., 5000)
2. Click "Listen"
3. Select a questions file
4. Enter the number of questions for the game
5. Click "Start Game" (requires at least 2 connected clients)

### Running a Client

```bash
python client.py
```

1. Enter server IP (default: 127.0.0.1 for local)
2. Enter server port (must match server's port)
3. Enter your player name
4. Click "Connect"
5. Wait for game to start, then answer each question by selecting A, B, or C
6. Click "Submit Answer" or press Enter

## Question File Format

Create a `.txt` file with questions in this format:
```
Question text here?
Option A
Option B
Option C
A

Another question?
First option
Second option
Third option
C
```

Each question is 5 lines: question text, three options, and the correct answer (A, B, or C).

## Scoring System

- **+1 point** for each correct answer
- **+N bonus points** for being the first to answer correctly (N = number of other players)
  - Example: In a 3-player game, first correct gets +2 bonus = +3 total

## Game Rules

- Minimum 2 players required to start/continue a game
- Game ends when all target questions are answered or only 1 player remains
- Final rankings are sent to all players at game end

## Technical Details

- **Protocol**: JSON messages over TCP sockets with length-prefixed headers
- **Threading**: Multi-threaded design for handling concurrent clients
- **GUI**: Built with tkinter for cross-platform compatibility
- **Thread Safety**: Uses locks for protecting shared game state

## Architecture

```
Server (server.py):
├── Accept client connections
├── Manage game state
├── Distribute questions
├── Process answers & calculate scores
└── Broadcast results

Client (client.py):
├── Connect to server
├── Display questions
├── Collect answers
└── Show live scoreboard
```

## Notes

- This project was created as a course assignment for CS408 at Sabancı University
- All game state is managed server-side for fairness and integrity
- Network messages are serialized as JSON for readability and compatibility

## License

This repository is intended for academic and educational use only.
