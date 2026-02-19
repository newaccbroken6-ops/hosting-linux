# -*- coding: utf-8 -*-
import discord
from discord.ext import commands
import subprocess
import sys
import os
import psutil
import sqlite3
import json
import logging
import threading
import re
import atexit
import zipfile
import tempfile
import shutil
from datetime import datetime, timedelta

# ==================== CONFIGURAZIONE ====================
DISCORD_TOKEN = "MTQ3MTc5ODUzMDc2NjE0NzY2NQ.GMoZQg.yXFEdiCZ1_Umm95eocnsONUfiBepUMrKjxY2H0"  # Metti il token Discord
OWNER_ID = 1280476609652195389  # Il tuo ID Discord
ADMIN_IDS = {1280476609652195389}  # Set di admin ID

# ✅ SOLO QUESTO CANALE - Metti il tuo ID canale
CANALE_AUTORIZZATO = 1471798326239428789  # Il bot risponde SOLO qui

# Limiti
FREE_USER_LIMIT = 3
SUBSCRIBED_USER_LIMIT = 15
ADMIN_LIMIT = 999

# Cartelle
BASE_DIR = os.path.abspath(os.path.dirname(__file__))
UPLOAD_BOTS_DIR = os.path.join(BASE_DIR, 'uploaded_bots')
DATABASE_PATH = os.path.join(BASE_DIR, 'bot_data.db')

# Crea cartelle
os.makedirs(UPLOAD_BOTS_DIR, exist_ok=True)

# ==================== LOGGING ====================
logging.basicConfig(level=logging.INFO, 
                   format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

# ==================== DATABASE ====================
def init_db():
    conn = sqlite3.connect(DATABASE_PATH)
    c = conn.cursor()
    c.execute('''CREATE TABLE IF NOT EXISTS subscriptions
                 (user_id INTEGER PRIMARY KEY, expiry TEXT)''')
    c.execute('''CREATE TABLE IF NOT EXISTS user_files
                 (user_id INTEGER, file_name TEXT, file_type TEXT,
                  PRIMARY KEY (user_id, file_name))''')
    c.execute('''CREATE TABLE IF NOT EXISTS active_users
                 (user_id INTEGER PRIMARY KEY)''')
    c.execute('''CREATE TABLE IF NOT EXISTS running_processes
                 (user_id INTEGER, file_name TEXT, pid INTEGER,
                  start_time TEXT, PRIMARY KEY (user_id, file_name))''')
    conn.commit()
    conn.close()

init_db()

# ==================== BOT DISCORD ====================
intents = discord.Intents.default()
intents.message_content = True
intents.members = True

bot = commands.Bot(command_prefix='!', intents=intents)

# Dizionario per i processi in esecuzione
running_processes = {}
user_subscriptions = {}
user_files = {}
active_users = set()
bot_locked = False

# ==================== FUNZIONI UTILITY ====================
def get_user_folder(user_id):
    folder = os.path.join(UPLOAD_BOTS_DIR, str(user_id))
    os.makedirs(folder, exist_ok=True)
    return folder

def get_user_file_limit(user_id):
    if user_id == OWNER_ID or user_id in ADMIN_IDS:
        return ADMIN_LIMIT
    if user_id in user_subscriptions:
        expiry = user_subscriptions.get(user_id, {}).get('expiry')
        if expiry and expiry > datetime.now():
            return SUBSCRIBED_USER_LIMIT
    return FREE_USER_LIMIT

def is_process_running(user_id, file_name):
    """Verifica se un processo è in esecuzione"""
    key = f"{user_id}_{file_name}"
    if key in running_processes:
        proc_info = running_processes[key]
        try:
            proc = psutil.Process(proc_info['pid'])
            return proc.is_running() and proc.status() != psutil.STATUS_ZOMBIE
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            del running_processes[key]
            return False
    return False

def kill_process(user_id, file_name):
    """Termina un processo"""
    key = f"{user_id}_{file_name}"
    if key in running_processes:
        try:
            proc = psutil.Process(running_processes[key]['pid'])
            proc.terminate()
            proc.wait(timeout=5)
        except:
            try:
                proc.kill()
            except:
                pass
        del running_processes[key]
        return True
    return False

# ==================== ✅ GESTIONE MESSAGGI - SOLO CANALE SPECIFICO ====================
@bot.event
async def on_message(message):
    # Ignora messaggi del bot stesso
    if message.author.bot:
        return
    
    # ✅ BLOCCO PRINCIPALE - Ignora TUTTO fuori dal canale autorizzato
    if message.channel.id != CANALE_AUTORIZZATO:
        return  # Non risponde in altri canali o DM
    
    # Aggiungi utente attivo
    if message.author.id not in active_users:
        active_users.add(message.author.id)
        # Notifica owner
        if OWNER_ID:
            try:
                owner = await bot.fetch_user(OWNER_ID)
                await owner.send(f"🎉 Nuovo utente: {message.author.name} (`{message.author.id}`)")
            except:
                pass
    
    # Gestione upload files
    if message.attachments:
        async for msg in message.channel.history(limit=5):
            if msg.author == message.author and msg.content.startswith('!upload'):
                await handle_file_upload(message)
                break
    
    await bot.process_commands(message)

# ==================== EVENTO READY ====================
@bot.event
async def on_ready():
    logger.info(f'{bot.user} è online!')
    
    # Ottieni il canale autorizzato
    canale = bot.get_channel(CANALE_AUTORIZZATO)
    if canale:
        await bot.change_presence(activity=discord.Activity(
            type=discord.ActivityType.watching, 
            name=f"#{canale.name} | !help"
        ))
        print(f"✅ Bot attivo nel canale: #{canale.name} ({CANALE_AUTORIZZATO})")
    else:
        print(f"⚠️ Canale {CANALE_AUTORIZZATO} non trovato!")

# ==================== COMANDI ====================
@bot.command(name='start')
async def start(ctx):
    """Mostra il menu principale"""
    user_id = ctx.author.id
    file_limit = get_user_file_limit(user_id)
    current_files = len(user_files.get(user_id, []))
    
    # Determina status
    if user_id == OWNER_ID:
        status = "👑 Owner"
    elif user_id in ADMIN_IDS:
        status = "🛡️ Admin"
    elif user_id in user_subscriptions:
        expiry = user_subscriptions.get(user_id, {}).get('expiry')
        if expiry and expiry > datetime.now():
            days = (expiry - datetime.now()).days
            status = f"⭐ Premium ({days} giorni rimasti)"
        else:
            status = "🆓 Free User"
    else:
        status = "🆓 Free User"
    
    embed = discord.Embed(
        title="🤖 Discord Bot Hosting",
        description=f"Ciao {ctx.author.mention}!",
        color=discord.Color.blue()
    )
    embed.add_field(name="🆔 User ID", value=f"`{user_id}`", inline=True)
    embed.add_field(name="🔰 Status", value=status, inline=True)
    embed.add_field(name="📁 Files", value=f"{current_files}/{file_limit}", inline=True)
    embed.add_field(name="📌 Comandi", value="""
    `!upload` - Carica un file
    `!files` - I tuoi file
    `!run <file>` - Esegui un file
    `!stop <file>` - Ferma un file
    `!logs <file>` - Vedi logs
    `!delete <file>` - Elimina file
    `!status` - Stato bot
    """, inline=False)
    embed.set_footer(text=f"Canale: #{ctx.channel.name}")
    
    await ctx.send(embed=embed)

@bot.command(name='menu')
async def help_command(ctx):
    """Mostra l'aiuto"""
    await start(ctx)  # Richiama il comando start per mostrare lo stesso menu

@bot.command(name='upload')
async def upload(ctx):
    """Carica un file Python/JS/ZIP"""
    user_id = ctx.author.id
    
    if bot_locked and user_id not in ADMIN_IDS and user_id != OWNER_ID:
        await ctx.send("🔒 Bot bloccato dall'admin.")
        return
    
    # Controllo limite
    file_limit = get_user_file_limit(user_id)
    current_files = len(user_files.get(user_id, []))
    
    if current_files >= file_limit:
        await ctx.send(f"⚠️ Limite files raggiunto ({current_files}/{file_limit}). Elimina prima qualche file.")
        return
    
    await ctx.send("📤 Invia il tuo file Python (`.py`), JavaScript (`.js`) o ZIP (`.zip`) come allegato in QUESTO canale!")

async def handle_file_upload(message):
    """Gestisce l'upload dei file"""
    user_id = message.author.id
    attachment = message.attachments[0]
    file_name = attachment.filename
    
    # Verifica estensione
    ext = os.path.splitext(file_name)[1].lower()
    if ext not in ['.py', '.js', '.zip']:
        await message.channel.send("❌ Solo file `.py`, `.js` o `.zip` sono supportati!")
        return
    
    # Verifica dimensione (max 10MB)
    if attachment.size > 10 * 1024 * 1024:
        await message.channel.send("❌ File troppo grande! Max 10MB.")
        return
    
    # Controllo limite
    file_limit = get_user_file_limit(user_id)
    current_files = len(user_files.get(user_id, []))
    
    if current_files >= file_limit:
        await message.channel.send(f"⚠️ Limite files raggiunto ({current_files}/{file_limit})")
        return
    
    # Download file
    status_msg = await message.channel.send(f"⏳ Downloading `{file_name}`...")
    
    try:
        file_content = await attachment.read()
        user_folder = get_user_folder(user_id)
        file_path = os.path.join(user_folder, file_name)
        
        with open(file_path, 'wb') as f:
            f.write(file_content)
        
        # Salva nel database
        if user_id not in user_files:
            user_files[user_id] = []
        user_files[user_id].append((file_name, ext[1:]))
        
        await status_msg.edit(content=f"✅ File `{file_name}` caricato con successo!")
        
        # Se è ZIP, estrai
        if ext == '.zip':
            await status_msg.edit(content=f"📦 Estraendo `{file_name}`...")
            await extract_zip(file_path, user_folder, message)
            
    except Exception as e:
        await status_msg.edit(content=f"❌ Errore: {str(e)}")

async def extract_zip(zip_path, user_folder, message):
    """Estrae file ZIP"""
    try:
        with zipfile.ZipFile(zip_path, 'r') as zip_ref:
            zip_ref.extractall(user_folder)
        
        # Cerca main script
        extracted_files = os.listdir(user_folder)
        main_script = None
        
        for f in ['main.py', 'bot.py', 'app.py', 'index.js', 'main.js']:
            if f in extracted_files:
                main_script = f
                break
        
        if main_script:
            ext = os.path.splitext(main_script)[1][1:]
            if user_files.get(message.author.id):
                if main_script not in [f[0] for f in user_files[message.author.id]]:
                    user_files[message.author.id].append((main_script, ext))
            
            await message.channel.send(f"✅ ZIP estratto! Script principale: `{main_script}`")
        else:
            await message.channel.send("⚠️ ZIP estratto ma nessuno script Python/JS trovato.")
            
    except Exception as e:
        await message.channel.send(f"❌ Errore estrazione ZIP: {str(e)}")

@bot.command(name='files')
async def list_files(ctx):
    """Mostra i tuoi file"""
    user_id = ctx.author.id
    files = user_files.get(user_id, [])
    
    if not files:
        await ctx.send("📂 Nessun file caricato.")
        return
    
    embed = discord.Embed(
        title="📂 I tuoi file",
        color=discord.Color.green()
    )
    
    for file_name, file_type in files:
        running = is_process_running(user_id, file_name)
        status = "🟢 Running" if running else "🔴 Stopped"
        embed.add_field(
            name=f"{file_name} ({file_type})",
            value=f"Status: {status}\n`!run {file_name}` | `!stop {file_name}`",
            inline=False
        )
    
    await ctx.send(embed=embed)

@bot.command(name='run')
async def run_script(ctx, file_name: str):
    """Esegue uno script"""
    user_id = ctx.author.id
    files = user_files.get(user_id, [])
    
    # Verifica file esista
    file_info = next((f for f in files if f[0] == file_name), None)
    if not file_info:
        await ctx.send(f"❌ File `{file_name}` non trovato.")
        return
    
    file_type = file_info[1]
    user_folder = get_user_folder(user_id)
    file_path = os.path.join(user_folder, file_name)
    
    if not os.path.exists(file_path):
        await ctx.send(f"❌ File `{file_name}` non esiste sul disco.")
        return
    
    if is_process_running(user_id, file_name):
        await ctx.send(f"⚠️ `{file_name}` è già in esecuzione.")
        return
    
    await ctx.send(f"⏳ Avvio `{file_name}`...")
    
    # Esegui in thread separato
    def run_in_thread():
        try:
            if file_type == 'py':
                process = subprocess.Popen(
                    [sys.executable, file_path],
                    cwd=user_folder,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True
                )
            elif file_type == 'js':
                process = subprocess.Popen(
                    ['node', file_path],
                    cwd=user_folder,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True
                )
            else:
                return
            
            key = f"{user_id}_{file_name}"
            running_processes[key] = {
                'pid': process.pid,
                'process': process,
                'start_time': datetime.now()
            }
            
        except Exception as e:
            logger.error(f"Errore avvio {file_name}: {e}")
    
    thread = threading.Thread(target=run_in_thread)
    thread.start()
    
    await ctx.send(f"✅ `{file_name}` avviato!")

@bot.command(name='stop')
async def stop_script(ctx, file_name: str):
    """Ferma uno script"""
    user_id = ctx.author.id
    
    if not is_process_running(user_id, file_name):
        await ctx.send(f"⚠️ `{file_name}` non è in esecuzione.")
        return
    
    if kill_process(user_id, file_name):
        await ctx.send(f"🛑 `{file_name}` fermato.")
    else:
        await ctx.send(f"❌ Errore nel fermare `{file_name}`.")

@bot.command(name='logs')
async def view_logs(ctx, file_name: str):
    """Visualizza i logs di uno script"""
    user_id = ctx.author.id
    user_folder = get_user_folder(user_id)
    log_path = os.path.join(user_folder, f"{os.path.splitext(file_name)[0]}.log")
    
    if not os.path.exists(log_path):
        await ctx.send(f"📝 Nessun log trovato per `{file_name}`.")
        return
    
    try:
        with open(log_path, 'r', encoding='utf-8', errors='ignore') as f:
            logs = f.read()[-1500:]  # Ultimi 1500 caratteri
        
        if len(logs) > 1900:
            logs = logs[-1900:]
        
        await ctx.send(f"📜 Logs per `{file_name}`:\n```\n{logs}\n```")
    except Exception as e:
        await ctx.send(f"❌ Errore lettura logs: {e}")

@bot.command(name='delete')
async def delete_file(ctx, file_name: str):
    """Elimina un file"""
    user_id = ctx.author.id
    
    # Ferma se in esecuzione
    if is_process_running(user_id, file_name):
        kill_process(user_id, file_name)
    
    # Rimuovi dal database
    if user_id in user_files:
        user_files[user_id] = [f for f in user_files[user_id] if f[0] != file_name]
    
    # Elimina file fisico
    user_folder = get_user_folder(user_id)
    file_path = os.path.join(user_folder, file_name)
    
    if os.path.exists(file_path):
        os.remove(file_path)
    
    # Elimina log
    log_path = os.path.join(user_folder, f"{os.path.splitext(file_name)[0]}.log")
    if os.path.exists(log_path):
        os.remove(log_path)
    
    await ctx.send(f"🗑️ File `{file_name}` eliminato.")

@bot.command(name='status')
async def bot_status(ctx):
    """Mostra lo stato del bot"""
    total_users = len(active_users)
    total_files = sum(len(files) for files in user_files.values())
    running = len(running_processes)
    
    embed = discord.Embed(
        title="📊 Stato Bot",
        color=discord.Color.blue()
    )
    embed.add_field(name="👥 Utenti totali", value=total_users, inline=True)
    embed.add_field(name="📂 Files totali", value=total_files, inline=True)
    embed.add_field(name="🟢 Processi attivi", value=running, inline=True)
    embed.add_field(name="🔒 Bot bloccato", value="✅ Sì" if bot_locked else "❌ No", inline=True)
    embed.add_field(name="📢 Canale", value=f"<#{CANALE_AUTORIZZATO}>", inline=True)
    
    await ctx.send(embed=embed)

# ==================== COMANDI ADMIN ====================
@bot.command(name='lock')
async def lock_bot(ctx):
    """Blocca il bot (solo admin)"""
    if ctx.author.id not in ADMIN_IDS and ctx.author.id != OWNER_ID:
        await ctx.send("❌ Non hai i permessi per usare questo comando.")
        return
    
    global bot_locked
    bot_locked = True
    await ctx.send("🔒 Bot bloccato. Solo admin possono usare comandi.")

@bot.command(name='unlock')
async def unlock_bot(ctx):
    """Sblocca il bot (solo admin)"""
    if ctx.author.id not in ADMIN_IDS and ctx.author.id != OWNER_ID:
        await ctx.send("❌ Non hai i permessi per usare questo comando.")
        return
    
    global bot_locked
    bot_locked = False
    await ctx.send("🔓 Bot sbloccato.")

@bot.command(name='addpremium')
async def add_premium(ctx, user_id: int, days: int):
    """Aggiunge premium a un utente"""
    if ctx.author.id not in ADMIN_IDS and ctx.author.id != OWNER_ID:
        await ctx.send("❌ Non hai i permessi per usare questo comando.")
        return
    
    expiry = datetime.now() + timedelta(days=days)
    user_subscriptions[user_id] = {'expiry': expiry}
    
    try:
        user = await bot.fetch_user(user_id)
        await user.send(f"🎉 Premium attivato per {days} giorni!")
    except:
        pass
    
    await ctx.send(f"✅ Premium aggiunto a `{user_id}` per {days} giorni.")

@bot.command(name='removepremium')
async def remove_premium(ctx, user_id: int):
    """Rimuove premium da un utente"""
    if ctx.author.id not in ADMIN_IDS and ctx.author.id != OWNER_ID:
        await ctx.send("❌ Non hai i permessi per usare questo comando.")
        return
    
    if user_id in user_subscriptions:
        del user_subscriptions[user_id]
        await ctx.send(f"✅ Premium rimosso da `{user_id}`.")
    else:
        await ctx.send(f"⚠️ Utente `{user_id}` non ha premium.")

@bot.command(name='runall')
async def run_all_scripts(ctx):
    """Avvia tutti gli script di tutti gli utenti"""
    if ctx.author.id not in ADMIN_IDS and ctx.author.id != OWNER_ID:
        await ctx.send("❌ Non hai i permessi per usare questo comando.")
        return
    
    await ctx.send("⏳ Avvio tutti gli script...")
    started = 0
    
    for user_id, files in user_files.items():
        for file_name, file_type in files:
            if not is_process_running(user_id, file_name):
                user_folder = get_user_folder(user_id)
                file_path = os.path.join(user_folder, file_name)
                
                if os.path.exists(file_path):
                    try:
                        if file_type == 'py':
                            process = subprocess.Popen([sys.executable, file_path], cwd=user_folder)
                        elif file_type == 'js':
                            process = subprocess.Popen(['node', file_path], cwd=user_folder)
                        
                        key = f"{user_id}_{file_name}"
                        running_processes[key] = {'pid': process.pid, 'process': process}
                        started += 1
                    except:
                        pass
    
    await ctx.send(f"✅ Avviati {started} script.")

# ==================== GESTIONE ERRORI ====================
@bot.event
async def on_command_error(ctx, error):
    if isinstance(error, commands.CommandNotFound):
        await ctx.send(f"❌ Comando non trovato. Usa `!help` per vedere i comandi.")
    elif isinstance(error, commands.MissingRequiredArgument):
        await ctx.send(f"❌ Argomento mancante. Usa `!help {ctx.command.name}` per vedere come usarlo.")
    else:
        logger.error(f"Errore: {error}")
        await ctx.send(f"❌ Errore: {str(error)}")

# ==================== CLEANUP ====================
def cleanup():
    """Pulisce i processi allo shutdown"""
    logger.info("Pulizia processi...")
    for key, proc_info in running_processes.items():
        try:
            proc = psutil.Process(proc_info['pid'])
            proc.terminate()
        except:
            pass

atexit.register(cleanup)

# ==================== AVVIO BOT ====================
if __name__ == '__main__':
    print("="*50)
    print("🤖 Avvio Discord Bot...")
    print(f"📢 Canale autorizzato: {CANALE_AUTORIZZATO}")
    print("="*50)
    
    if DISCORD_TOKEN == "IL_TUO_TOKEN_DISCORD_QUI":
        print("❌ ERRORE: Devi inserire il token Discord!")
        print("📝 Apri il file e cambia DISCORD_TOKEN con il tuo token")
    else:
        bot.run(DISCORD_TOKEN)