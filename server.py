import asyncio
import websockets
import json
import random

connected_players = set()
player_sockets = {}  # Map player_num to websocket
ball_position = {"x": 400, "y": 300}  # Center of canvas
ball_velocity = {"x": 0, "y": 0}  # Ball starts stationary
paddle_positions = {1: {"x": 20, "y": 250}, 2: {"x": 765, "y": 250}}  # X and Y for each paddle
scores = {1: 0, 2: 0}  # Player scores
last_touch = None  # Track which player last touched the ball
game_started = False  # Track if game has started

def launch_ball():
    """Launch ball randomly to left or right with high velocity"""
    global ball_velocity, game_started
    direction = random.choice([-1, 1])  # -1 for left, 1 for right
    ball_velocity["x"] = direction * 12  # High horizontal velocity
    ball_velocity["y"] = random.uniform(-3, 3)  # Small random vertical velocity
    game_started = True

async def handler(websocket):
    # Register player
    connected_players.add(websocket)
    player_num = len(connected_players)
    player_sockets[player_num] = websocket

    try:
        # Send player number to the client
        await websocket.send(json.dumps({
            "type": "player_assigned",
            "player": player_num
        }))

        # Send initial ball position
        await websocket.send(json.dumps({
            "type": "ball_update",
            "position": ball_position
        }))

        # Send current scores
        await websocket.send(json.dumps({
            "type": "score_update",
            "scores": scores
        }))

        # Send current paddle positions
        await websocket.send(json.dumps({
            "type": "paddle_update",
            "positions": paddle_positions
        }))

        # Broadcast player count to all clients
        await broadcast(json.dumps({
            "type": "player_count",
            "count": len(connected_players)
        }))

        # Launch ball when 2 players connect
        global game_started
        if len(connected_players) == 2 and not game_started:
            await asyncio.sleep(1)  # Brief delay before launch
            launch_ball()
            await broadcast(json.dumps({
                "type": "ball_update",
                "position": ball_position
            }))

        # Handle messages
        async for message in websocket:
            data = json.loads(message)

            # Handle movement with WASD
            if data.get("type") == "move":
                direction = data.get("direction")
                speed = 15
                paddle_height = 100
                paddle_width = 15
                ball_radius = 10

                current_pos = paddle_positions[player_num]

                # W/S control paddle (up/down only)
                if direction == "W":
                    paddle_positions[player_num]["y"] = max(0, current_pos["y"] - speed)
                elif direction == "S":
                    paddle_positions[player_num]["y"] = min(600 - paddle_height, current_pos["y"] + speed)
                # A/D keys do nothing - paddles only move vertically

                # Check collision with ball - push ball when paddle hits it
                paddle = paddle_positions[player_num]
                global last_touch

                # Check if paddle overlaps with ball (only for W/S movement)
                if direction in ["W", "S"]:
                    if (ball_position["x"] + ball_radius >= paddle["x"] and
                        ball_position["x"] - ball_radius <= paddle["x"] + paddle_width and
                        ball_position["y"] + ball_radius >= paddle["y"] and
                        ball_position["y"] - ball_radius <= paddle["y"] + paddle_height):

                        last_touch = player_num

                        # Push ball in the SAME direction as paddle movement
                        push_strength = 8
                        if direction == "W":
                            ball_velocity["y"] = -push_strength  # Paddle moves up, ball goes up
                        elif direction == "S":
                            ball_velocity["y"] = push_strength  # Paddle moves down, ball goes down

                # Broadcast paddle update
                await broadcast(json.dumps({
                    "type": "paddle_update",
                    "positions": paddle_positions
                }))
    finally:
        # Unregister player
        connected_players.remove(websocket)
        if player_num in player_sockets:
            del player_sockets[player_num]
        await broadcast(json.dumps({
            "type": "player_count",
            "count": len(connected_players)
        }))

async def broadcast(message, exclude=None):
    for player in connected_players:
        if player != exclude:
            await player.send(message)

async def game_loop():
    """Continuous game loop for ball physics"""
    global ball_position, ball_velocity, last_touch, scores

    while True:
        await asyncio.sleep(0.016)  # ~60 FPS

        # Only move ball if it has velocity
        if ball_velocity["x"] != 0 or ball_velocity["y"] != 0:
            # Store old position for collision resolution
            old_x = ball_position["x"]
            old_y = ball_position["y"]

            # Move ball
            ball_position["x"] += ball_velocity["x"]
            ball_position["y"] += ball_velocity["y"]

            # Check collision with both paddles
            ball_radius = 10
            paddle_width = 15
            paddle_height = 100

            for player_num, paddle_pos in paddle_positions.items():
                if (ball_position["x"] + ball_radius >= paddle_pos["x"] and
                    ball_position["x"] - ball_radius <= paddle_pos["x"] + paddle_width and
                    ball_position["y"] + ball_radius >= paddle_pos["y"] and
                    ball_position["y"] - ball_radius <= paddle_pos["y"] + paddle_height):

                    # Ball hit paddle - send it back to the other player
                    last_touch = player_num  # Track who last hit the ball

                    # Reverse horizontal direction with high speed
                    ball_velocity["x"] = -ball_velocity["x"] * 4

                    # Add slight vertical velocity based on where ball hit paddle
                    paddle_center_y = paddle_pos["y"] + paddle_height / 2
                    hit_offset = (ball_position["y"] - paddle_center_y) / (paddle_height / 2)
                    ball_velocity["y"] += hit_offset * 3  # Add spin based on hit position

                    # Push ball out of paddle to prevent sticking
                    if ball_velocity["x"] > 0:
                        ball_position["x"] = paddle_pos["x"] + paddle_width + ball_radius
                    else:
                        ball_position["x"] = paddle_pos["x"] - ball_radius

                    break

            # Apply friction to slow down ball
            ball_velocity["x"] *= 0.98
            ball_velocity["y"] *= 0.98

            # Stop ball if moving very slowly
            if abs(ball_velocity["x"]) < 0.1:
                ball_velocity["x"] = 0
            if abs(ball_velocity["y"]) < 0.1:
                ball_velocity["y"] = 0

            # Check if ball is out of bounds
            if ball_position["x"] < 0 or ball_position["x"] > 800 or ball_position["y"] < 0 or ball_position["y"] > 600:
                if last_touch:
                    # Other player scores
                    other_player = 2 if last_touch == 1 else 1
                    scores[other_player] += 1

                    await broadcast(json.dumps({
                        "type": "out_of_bounds",
                        "player": last_touch,
                        "scorer": other_player
                    }))

                    await broadcast(json.dumps({
                        "type": "score_update",
                        "scores": scores
                    }))

                # Reset ball to center
                ball_position["x"] = 400
                ball_position["y"] = 300
                ball_velocity["x"] = 0
                ball_velocity["y"] = 0
                last_touch = None

                # Wait a moment then relaunch ball
                await asyncio.sleep(2)
                launch_ball()

            # Broadcast ball update
            await broadcast(json.dumps({
                "type": "ball_update",
                "position": ball_position
            }))

async def main():
    # Start game loop
    asyncio.create_task(game_loop())

    async with websockets.serve(handler, "localhost", 8765):
        print("WebSocket server running on ws://localhost:8765")
        await asyncio.Future()  # Run forever

if __name__ == "__main__":
    asyncio.run(main())
