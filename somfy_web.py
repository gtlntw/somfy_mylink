import os
import json
from flask import Flask, jsonify, request, send_from_directory
import somfy_mylink

app = Flask(__name__)

# Very basic HTML frontend with some CSS for layout
HTML_UI = """<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Somfy Local Control</title>
    <style>
        :root {
            --bg: #0f172a; --panel: #1e293b; --text: #f8fafc;
            --btn: #334155; --btn-hover: #475569;
            --primary: #3b82f6; --primary-hover: #2563eb;
            --success: #10b981; --error: #ef4444;
        }
        body {
            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
            background-color: var(--bg); color: var(--text);
            margin: 0; padding: 20px;
            display: flex; flex-direction: column; align-items: center;
        }
        .container { max-width: 800px; width: 100%; }
        h1 { text-align: center; margin-bottom: 5px; font-weight: 600; }
        .subtitle { text-align: center; color: #94a3b8; font-size: 0.9rem; margin-bottom: 30px; }
        
        .section-title { font-size: 1.2rem; border-bottom: 1px solid var(--panel); padding-bottom: 10px; margin-top: 30px; }
        
        .grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(300px, 1fr)); gap: 15px; margin-top: 15px; }
        .card {
            background: var(--panel); border-radius: 12px; padding: 15px;
            box-shadow: 0 4px 6px -1px rgba(0, 0, 0, 0.1);
            display: flex; flex-direction: column; justify-content: space-between;
        }
        .card h3 { margin: 0 0 15px 0; font-size: 1.1rem; }
        
        .btn-group { display: flex; gap: 8px; }
        button {
            flex: 1; border: none; border-radius: 8px; padding: 12px;
            font-size: 1rem; font-weight: 600; cursor: pointer;
            background-color: var(--btn); color: var(--text);
            transition: background 0.2s, transform 0.1s;
        }
        button:active { transform: scale(0.96); }
        button:hover { background-color: var(--btn-hover); }
        button.primary { background-color: var(--primary); }
        button.primary:hover { background-color: var(--primary-hover); }
        
        .scene-card button { width: 100%; background-color: #4f46e5; }
        .scene-card button:hover { background-color: #4338ca; }
        
        #toast {
            position: fixed; bottom: 20px; right: 20px;
            background: var(--panel); color: var(--text);
            padding: 12px 20px; border-radius: 8px;
            box-shadow: 0 10px 15px -3px rgba(0,0,0,0.3);
            transform: translateY(150%); transition: transform 0.3s cubic-bezier(0.4, 0, 0.2, 1);
            z-index: 1000; border-left: 4px solid var(--primary);
        }
        #toast.show { transform: translateY(0); }
        #toast.success { border-left-color: var(--success); }
        #toast.error { border-left-color: var(--error); }
        
        .global-controls { display: flex; gap: 10px; margin-top: 15px; flex-wrap: wrap; justify-content: center; }
        
        .loader {
            border: 3px solid rgba(255,255,255,0.1); border-top: 3px solid var(--primary);
            border-radius: 50%; width: 20px; height: 20px; animation: spin 1s linear infinite;
            margin: 40px auto;
        }
        @keyframes spin { 0% { transform: rotate(0deg); } 100% { transform: rotate(360deg); } }
        
        .hidden { display: none !important; }
    </style>
</head>
<body>
    <div class="container">
        <h1>Somfy myLink</h1>
        <div class="subtitle">Local Network Control</div>
        
        <div id="loading" class="loader"></div>
        <div id="app" class="hidden">
            <h2 class="section-title">Global Controls</h2>
            <div class="global-controls">
                <button onclick="moveAll('up')">↑ Open All</button>
                <button onclick="moveAll('down')">↓ Close All</button>
                <button onclick="moveAll('stop')">■ Stop All</button>
                <button style="background:var(--panel)" onclick="forceRefresh()">↻ Refresh</button>
            </div>

            <h2 class="section-title">Shades</h2>
            <div class="grid" id="shades-grid"></div>

            <h2 class="section-title">Scenes</h2>
            <div class="grid" id="scenes-grid"></div>
        </div>
    </div>
    
    <div id="toast">Ready</div>

    <script>
        const API_BASE = '/api';
        let shades = [];
        let scenes = [];

        async function init(force = false) {
            try {
                if(force) {
                    document.getElementById('app').classList.add('hidden');
                    document.getElementById('loading').classList.remove('hidden');
                }
                console.log("Fetching API data...");
                const urlSuffix = force ? '?refresh=1' : '';
                const [shadesRes, scenesRes] = await Promise.all([
                    fetch(`${API_BASE}/shades` + urlSuffix),
                    fetch(`${API_BASE}/scenes` + urlSuffix)
                ]);
                
                if (!shadesRes.ok) throw new Error(`Shades API error: ${shadesRes.status}`);
                if (!scenesRes.ok) throw new Error(`Scenes API error: ${scenesRes.status}`);
                
                shades = await shadesRes.json();
                scenes = await scenesRes.json();
                
                console.log("Loaded", shades.length, "shades", scenes.length, "scenes");
                render();
            } catch (e) {
                console.error(e);
                showToast('Failed to load devices: ' + e.message, 'error');
                document.getElementById('shades-grid').innerHTML = `<p style="color:var(--error)">Error loading shades. Check server logs.</p>`;
            } finally {
                // Always hide loading spinner and show app
                document.getElementById('loading').classList.add('hidden');
                document.getElementById('app').classList.remove('hidden');
            }
        }
        
        function forceRefresh() {
            init(true);
        }

        function render() {
            const shadesGrid = document.getElementById('shades-grid');
            shadesGrid.innerHTML = shades.map(s => `
                <div class="card">
                    <h3>${s.name}</h3>
                    <div class="btn-group">
                        <button onclick="moveShade('${s.targetID}', 'up')">↑</button>
                        <button onclick="moveShade('${s.targetID}', 'stop')">■</button>
                        <button onclick="moveShade('${s.targetID}', 'down')">↓</button>
                    </div>
                </div>
            `).join('');

            const scenesGrid = document.getElementById('scenes-grid');
            scenesGrid.innerHTML = scenes.map(s => `
                <div class="card scene-card">
                    <button onclick="runScene(${s.sceneID})">🎬 ${s.name}</button>
                </div>
            `).join('');
        }

        async function moveShade(targetID, direction) {
            try {
                const res = await fetch(`${API_BASE}/shade/${targetID}/move`, {
                    method: 'POST',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({direction})
                });
                const data = await res.json();
                if (data.error) throw new Error(data.error);
                showToast(`Command sent: ${direction}`, 'success');
            } catch (e) {
                showToast(e.message, 'error');
            }
        }
        
        async function moveAll(direction) {
            try {
                const res = await fetch(`${API_BASE}/shades/all/move`, {
                    method: 'POST',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({direction})
                });
                const data = await res.json();
                if (data.error) throw new Error(data.error);
                showToast(`All shades: ${direction}`, 'success');
            } catch (e) {
                showToast(e.message, 'error');
            }
        }

        async function runScene(sceneID) {
            try {
                const res = await fetch(`${API_BASE}/scene/${sceneID}/run`, { method: 'POST' });
                const data = await res.json();
                if (data.error) throw new Error(data.error);
                showToast(`Started scene`, 'success');
            } catch (e) {
                showToast(e.message, 'error');
            }
        }

        function showToast(msg, type='success') {
            const t = document.getElementById('toast');
            t.textContent = msg;
            t.className = 'show ' + type;
            setTimeout(() => t.className = '', 3000);
        }

        init();
    </script>
</body>
</html>
"""

# Global cache for devices so the webpage loads instantly
_CACHE = {"shades": [], "scenes": []}

def refresh_cache():
    print("Pre-fetching Somfy data...")
    import importlib
    importlib.reload(somfy_mylink) # Force reloading the module in case it changed
    _CACHE["shades"] = somfy_mylink.get_shades()
    _CACHE["scenes"] = somfy_mylink.get_scenes()
    print(f"Loaded {len(_CACHE['shades'])} shades and {len(_CACHE['scenes'])} scenes.")

@app.route('/')
def index():
    return HTML_UI

@app.route('/api/shades')
def api_shades():
    if not _CACHE["shades"] or request.args.get('refresh'):
        refresh_cache()
    return jsonify(_CACHE["shades"])

@app.route('/api/scenes')
def api_scenes():
    if not _CACHE["scenes"] or request.args.get('refresh'):
        refresh_cache()
    return jsonify(_CACHE["scenes"])

@app.route('/api/shade/<target_id>/move', methods=['POST'])
def api_move_shade(target_id):
    direction = request.json.get('direction')
    try:
        if direction == 'up':
            res = somfy_mylink.shade_up(target_id)
        elif direction == 'down':
            res = somfy_mylink.shade_down(target_id)
        elif direction == 'stop':
            res = somfy_mylink.shade_stop(target_id)
        else:
            return jsonify({"error": "Invalid direction"}), 400
            
        if "error" in res:
            return jsonify({"error": res["error"].get("message", "API Error")}), 500
        return jsonify({"status": "ok", "result": res})
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route('/api/shades/all/move', methods=['POST'])
def api_move_all():
    direction = request.json.get('direction')
    if not _CACHE["shades"]:
        refresh_cache()
    
    results = []
    try:
        for sh in _CACHE["shades"]:
            if direction == 'up':
                results.append(somfy_mylink.shade_up(sh["targetID"]))
            elif direction == 'down':
                results.append(somfy_mylink.shade_down(sh["targetID"]))
            elif direction == 'stop':
                results.append(somfy_mylink.shade_stop(sh["targetID"]))
        return jsonify({"status": "ok", "count": len(results)})
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route('/api/scene/<int:scene_id>/run', methods=['POST'])
def api_run_scene(scene_id):
    try:
        res = somfy_mylink.run_scene(scene_id)
        if "error" in res:
            return jsonify({"error": res["error"].get("message", "API Error")}), 500
        return jsonify({"status": "ok"})
    except Exception as e:
        return jsonify({"error": str(e)}), 500

if __name__ == '__main__':
    # Pre-fetch cache in background thread before starting
    import threading
    threading.Thread(target=refresh_cache, daemon=True).start()
    
    # Run the web UI
    print("="*60)
    print("🌟 SOMFY WEB UI RUNNING!")
    print("🌟 Open your browser to: http://127.0.0.1:8080")
    print("="*60)
    app.run(host='0.0.0.0', port=8080, use_reloader=False)
