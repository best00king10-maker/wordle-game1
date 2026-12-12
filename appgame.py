import eventlet
eventlet.monkey_patch()

from flask import Flask, render_template, request
from flask_socketio import SocketIO, join_room, emit
import os

app = Flask(__name__)
app.config['SECRET_KEY'] = 'secret!'
socketio = SocketIO(app)

rooms_data = {}

@app.route('/')
def index():
    return render_template('login.html')

@app.route('/lobby')
def lobby():
    return render_template('lobby.html')

@app.route('/game')
def game():
    return render_template('index.html')

@socketio.on('create_room')
def on_create_room(data):
    room = data['room'].strip()
    username = data['username']
    word_length = int(data.get('word_length', 5))
    
    if room in rooms_data and rooms_data[room]['creator_sid'] is not None:
        emit('error_msg', {'msg': 'این اتاق قبلا ساخته شده است!'})
        return

    join_room(room)
    rooms_data[room] = {
        'creator_sid': request.sid,
        'creator_name': username,
        'guest_sid': None,
        'guest_name': 'در انتظار...',
        'word': '',
        'word_length': word_length,
        'tries_left': 6,
        'status': 'waiting',
        'creator_score': 0,
        'guest_score': 0
    }
    
    emit('room_created', {'room': room, 'username': username, 'creator_name': username})

@socketio.on('join_room_event')
def on_join_room(data):
    room = data['room'].strip()
    username = data['username']
    
    if room not in rooms_data:
        emit('error_msg', {'msg': 'اتاقی با این نام وجود ندارد!'})
        return
    
    if rooms_data[room]['guest_sid'] is not None:
        emit('error_msg', {'msg': 'این اتاق پر است!'})
        return

    join_room(room)
    rooms_data[room]['guest_sid'] = request.sid
    rooms_data[room]['guest_name'] = username
    
    emit('update_names', {
        'creator_name': rooms_data[room]['creator_name'],
        'guest_name': rooms_data[room]['guest_name'],
        'word_length': rooms_data[room]['word_length']
    }, to=room)

    emit('game_start', {
        'creator_name': rooms_data[room]['creator_name'],
        'guest_name': rooms_data[room]['guest_name'],
        'word_length': rooms_data[room]['word_length'],
        'message': f'هر دو بازیکن حاضرند. {rooms_data[room]["creator_name"]} باید یک کلمه {rooms_data[room]["word_length"]} حرفی انتخاب کند.'
    }, to=room)

@socketio.on('rejoin_room')
def on_rejoin_room(data):
    room = data['room']
    if room and room in rooms_data:
        join_room(room)
        emit('update_names', {
            'creator_name': rooms_data[room]['creator_name'],
            'guest_name': rooms_data[room]['guest_name'],
            'word_length': rooms_data[room]['word_length']
        }, to=request.sid)

@socketio.on('set_word')
def on_set_word(data):
    room = data['room']
    word = data['word'].strip()
    
    if room in rooms_data:
        req_len = rooms_data[room]['word_length']
        if len(word) == req_len:
            rooms_data[room]['word'] = word
            rooms_data[room]['tries_left'] = 6
            rooms_data[room]['status'] = 'playing'
            rooms_data[room]['creator_score'] = 0
            rooms_data[room]['guest_score'] = 0

            emit('game_started', {
                'message': f'کلمه انتخاب شد! حالا {rooms_data[room]["guest_name"]} باید حدس بزند.',
                'creator_score': 0,
                'guest_score': 0
            }, to=room)
        else:
            emit('error_msg', {'msg': f'کلمه باید دقیقا {req_len} حرف باشد!'}, to=request.sid)

@socketio.on('guess')
def handle_guess(data):
    room = data['room']
    guess = data['word'].strip()
    
    if room not in rooms_data or rooms_data[room]['status'] != 'playing':
        return
        
    target = rooms_data[room]['word']
    req_len = rooms_data[room]['word_length']
    
    if len(guess) != req_len:
        emit('error_msg', {'msg': f'حدس باید دقیقا {req_len} حرف باشد!'}, to=request.sid)
        return

    result = []
    target_chars = list(target)
    guess_chars = list(guess)
    
    for i in range(req_len):
        if guess_chars[i] == target_chars[i]:
            result.append('green')
            target_chars[i] = None
        else:
            result.append(None)
            
    for i in range(req_len):
        if result[i] is None:
            if guess_chars[i] in target_chars:
                result[i] = 'yellow'
                target_chars[target_chars.index(guess_chars[i])] = None
            else:
                result[i] = 'gray'

    round_score = 0
    counted_yellows = set()
    for i in range(req_len):
        if result[i] == 'green':
            round_score += 10
        elif result[i] == 'yellow':
            if guess_chars[i] not in counted_yellows:
                round_score += 5
                counted_yellows.add(guess_chars[i])

    is_correct = (guess == target)
    if is_correct:
        round_score += 50

    rooms_data[room]['guest_score'] += round_score
    rooms_data[room]['tries_left'] -= 1
    
    emit('new_guess', {
        'word': guess,
        'result': result,
        'tries_left': rooms_data[room]['tries_left'],
        'round_score': round_score,
        'guest_total_score': rooms_data[room]['guest_score'],
        'creator_total_score': rooms_data[room]['creator_score'],
        'is_correct': is_correct,
        'word_length': req_len
    }, to=room)

    if is_correct or rooms_data[room]['tries_left'] == 0:
        rooms_data[room]['status'] = 'finished'
        
        if is_correct:
            msg = f'آفرین! {rooms_data[room]["guest_name"]} برنده شد. کلمه {target} بود.'
        else:
            msg = f'بازی تموم شد! {rooms_data[room]["creator_name"]} برنده شد. کلمه {target} بود.'
        
        old_creator_name = rooms_data[room]['creator_name']
        old_guest_name = rooms_data[room]['guest_name']
        
        rooms_data[room]['creator_name'] = old_guest_name
        rooms_data[room]['guest_name'] = old_creator_name
        rooms_data[room]['creator_sid'], rooms_data[room]['guest_sid'] = rooms_data[room]['guest_sid'], rooms_data[room]['creator_sid']
        
        emit('game_over', {
            'msg': msg, 
            'new_creator_name': rooms_data[room]['creator_name'],
            'new_guest_name': rooms_data[room]['guest_name']
        }, to=room)

if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5000))
    socketio.run(app, host='0.0.0.0', port=port)