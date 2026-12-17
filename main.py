import asyncio
import inspect
import os
import platform
import re
import struct
import subprocess
import threading
import time
import flet as ft

try:
    import flet_audio as fta
    HAS_FLET_AUDIO = True
except ImportError:
    fta = None
    HAS_FLET_AUDIO = False

try:
    import edge_tts
    HAS_EDGE_TTS = True
except ImportError:
    edge_tts = None
    HAS_EDGE_TTS = False

try:
    from PIL import Image as PILImage
    HAS_PIL = True
except ImportError:
    PILImage = None
    HAS_PIL = False

# ================= RUTAS Y CONFIGURACIÓN =================
MEMORIA_INTERNA = "/storage/emulated/0" if os.path.isdir("/storage/emulated/0") else "/sdcard"
RUTA_MANGAS = os.path.join(MEMORIA_INTERNA, "Download", "Mangas")
CARPETA_AUDIOS_BASE = os.path.join(RUTA_MANGAS, "audios_generados")
CARPETA_GUIONES = os.path.join(RUTA_MANGAS, "guiones")
CARPETA_SALIDA_GUI = os.path.join(CARPETA_GUIONES, "Salida")
CARPETA_OCR_SALIDA = os.path.join(CARPETA_GUIONES, "OCR")
SUB_VINETAS = "Vinetas"
SUB_DIALOGOS = "Dialogos"

PREFIJO_VINETA = "viñeta"
DIGITOS_VINETA = 4
LINEAS_EN_BLANCO_SEP = 1

EXTENSIONES_IMG = (".png", ".jpg", ".jpeg", ".webp", ".bmp")
EXTENSIONES_AUD = (".mp3", ".ogg")

VOCES_DISPONIBLES = [
    "es-MX-DaliaNeural",
    "es-MX-JorgeNeural",
    "es-ES-ElviraNeural",
    "es-ES-AlvaroNeural",
    "es-AR-ElenaNeural",
    "es-CO-SalomeNeural",
]

OPCIONES_VEL_COMIC = [
    "Aún más lento",
    "Muy lento",
    "Lento",
    "Leve",
    "Normal",
    "Rápido",
    "Muy rápido",
    "Aún más rápido",
]
OPCIONES_VEL_LARGA = ["Muy lento", "Lento", "Leve", "Normal", "Rápido", "Muy rápido"]
TIEMPOS_QUIETA = ["0.0s", "0.5s", "1.0s", "1.5s", "2.0s", "3.0s"]
PAUSAS_SIN_AUDIO = ["2.0s", "3.0s", "4.0s", "5.0s", "7.0s", "10.0s"]
ESPERAS_POST_AUDIO = ["0.0s", "1.0s", "1.5s", "2.0s", "3.0s", "4.0s", "5.0s"]
REPETICIONES_LARGA = ["1x", "2x", "3x"]

# Escala progresiva real de menor a mayor velocidad
VEL_COMIC_PX_SEG = {
    "Aún más lento": 26.0,
    "Muy lento": 46.0,
    "Lento": 74.0,
    "Leve": 115.0,
    "Normal": 175.0,
    "Rápido": 275.0,
    "Muy rápido": 430.0,
    "Aún más rápido": 680.0,
}

FACTOR_LARGA = {
    "Muy lento": 0.45,
    "Lento": 0.65,
    "Leve": 0.85,
    "Normal": 1.15,
    "Rápido": 1.65,
    "Muy rápido": 2.35,
}

ETIQUETA_PASO = {
    "abajo": "↓ Abajo",
    "centro": "• Centro",
    "arriba": "↑ Arriba",
}

RE_ROTULO_SEP = re.compile(
    r"^[\s>\-*#\[\(]*(?:imagen|image|img|panel|viñeta|vineta|cuadro)"
    r"[\s._:#°ºn\-]*([0-9]{1,6})[\s.:)\]\-*_>]*$",
    re.IGNORECASE,
)

# Tablas MPEG para estimar duración real de MP3 sin dependencias externas
_BITRATES_V1_L3 = [0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320, 0]
_BITRATES_V2_L3 = [0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160, 0]
_SAMPLERATES_V1 = [44100, 48000, 32000, 0]
_SAMPLERATES_V2 = [22050, 24000, 16000, 0]
_SAMPLERATES_V25 = [11025, 12000, 8000, 0]


def duracion_mp3_segundos(ruta_mp3):
    """Calcula duración aproximada real del MP3 desde su cabecera o tamaño."""
    if not ruta_mp3 or not os.path.isfile(ruta_mp3):
        return 2.2
    try:
        tam = os.path.getsize(ruta_mp3)
        if tam <= 0:
            return 2.0

        with open(ruta_mp3, "rb") as f:
            data = f.read(min(tam, 65536))

        offset = 0
        if len(data) >= 10 and data[:3] == b"ID3":
            tag_size = (
                ((data[6] & 0x7F) << 21)
                | ((data[7] & 0x7F) << 14)
                | ((data[8] & 0x7F) << 7)
                | (data[9] & 0x7F)
            )
            offset = 10 + tag_size

        limit = min(len(data) - 4, max(0, offset + 8192))
        for i in range(max(0, offset), limit):
            b0, b1, b2 = data[i], data[i + 1], data[i + 2]
            if b0 == 0xFF and (b1 & 0xE0) == 0xE0:
                ver_bits = (b1 >> 3) & 0x03
                layer_bits = (b1 >> 1) & 0x03
                br_idx = (b2 >> 4) & 0x0F
                sr_idx = (b2 >> 2) & 0x03
                if ver_bits == 1 or layer_bits == 0 or br_idx in (0, 15) or sr_idx == 3:
                    continue
                if ver_bits == 3:
                    kbps = _BITRATES_V1_L3[br_idx]
                    sr = _SAMPLERATES_V1[sr_idx]
                elif ver_bits == 2:
                    kbps = _BITRATES_V2_L3[br_idx]
                    sr = _SAMPLERATES_V2[sr_idx]
                else:
                    kbps = _BITRATES_V2_L3[br_idx]
                    sr = _SAMPLERATES_V25[sr_idx]

                if kbps > 0 and sr > 0:
                    audio_bytes = max(1, tam - offset)
                    dur_calc = (audio_bytes * 8.0) / (kbps * 1000.0)
                    return max(1.6, min(90.0, dur_calc))

        return max(1.8, min(90.0, tam / 4500.0))
    except Exception:
        return 2.5


# ================= HELPERS COMPATIBILIDAD FLET =================
def _alineacion_centro():
    try:
        if hasattr(ft, "Alignment") and hasattr(ft.Alignment, "CENTER"):
            return ft.Alignment.CENTER
    except Exception:
        pass
    try:
        if hasattr(ft, "alignment") and hasattr(ft.alignment, "center"):
            return ft.alignment.center
    except Exception:
        pass
    try:
        if hasattr(ft, "Alignment"):
            return ft.Alignment(0, 0)
    except Exception:
        pass
    return None


def _padding_simetrico(horizontal=10, vertical=6):
    try:
        if hasattr(ft, "Padding") and hasattr(ft.Padding, "symmetric"):
            return ft.Padding.symmetric(horizontal=horizontal, vertical=vertical)
    except Exception:
        pass
    try:
        if hasattr(ft, "padding") and hasattr(ft.padding, "symmetric"):
            return ft.padding.symmetric(horizontal=horizontal, vertical=vertical)
    except Exception:
        pass
    try:
        if hasattr(ft, "Padding"):
            return ft.Padding(left=horizontal, top=vertical, right=horizontal, bottom=vertical)
    except Exception:
        pass
    return 8


def _set_btn_text(btn, nuevo_texto):
    try:
        if hasattr(btn, "text") and isinstance(getattr(btn, "text", None), str):
            btn.text = nuevo_texto
            return
    except Exception:
        pass
    try:
        if hasattr(btn, "content"):
            if isinstance(btn.content, ft.Text):
                btn.content.value = nuevo_texto
            else:
                btn.content = ft.Text(nuevo_texto)
            return
    except Exception:
        pass
    try:
        btn.text = nuevo_texto
    except Exception:
        pass


def _curva_lineal():
    try:
        if hasattr(ft, "AnimationCurve") and hasattr(ft.AnimationCurve, "LINEAR"):
            return ft.AnimationCurve.LINEAR
    except Exception:
        pass
    return None


# ================= UTILIDADES DE TEXTO Y ARCHIVOS =================
def clave_natural(nombre):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", nombre or "")]


def sanear_nombre(nombre):
    limpio = re.sub(r'[\\/:*?"<>|]+', "_", (nombre or "").strip())
    limpio = re.sub(r"\s+", "_", limpio).strip("_")
    return limpio or "comic_cap_1"


def normalizar_clave_stem(stem):
    s = (stem or "").strip().lower().replace("ñ", "n")
    return re.sub(r"[_\-\s]+", " ", s).strip()


def leer_texto_seguro(ruta):
    with open(ruta, "rb") as f:
        d = f.read()
    if d.startswith((b"\xff\xfe", b"\xfe\xff")):
        return d.decode("utf-16")
    for cod in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            return d.decode(cod)
        except UnicodeDecodeError:
            continue
    return d.decode("utf-8", errors="replace")


def normalizar_texto_guion(texto):
    """Limpia espacios no separables y espacios laterales sin alterar puntuación ni etiquetas."""
    limpio = (texto or "").replace("\xa0", " ").replace("\r\n", "\n").replace("\r", "\n")
    lineas = [ln.strip() for ln in limpio.splitlines()]
    return "\n".join(lineas).strip()


def _limpiar_bloque_sep(buf):
    while buf and not buf[0].strip():
        buf.pop(0)
    while buf and not buf[-1].strip():
        buf.pop()
    return "\n".join(buf)


def separar_guion_en_dos_listas(texto):
    """Separa bloques de guion conservando múltiples diálogos por misma Imagen N."""
    vinetas, bloques, vacios, previo, buf = [], [], [], [], []
    conteo_img = {}
    texto_limpio = (texto or "").replace("\xa0", " ").replace("\r\n", "\n").replace("\r", "\n")

    for linea in texto_limpio.splitlines():
        m = RE_ROTULO_SEP.match(linea.strip())
        if m:
            b = _limpiar_bloque_sep(buf)
            buf = []
            if vinetas:
                if b:
                    bloques.append(b)
                else:
                    vacios.append(vinetas[-1])
            elif b:
                previo.append(b)
            num_img = int(m.group(1))
            conteo_img[num_img] = conteo_img.get(num_img, 0) + 1
            sub_idx = conteo_img[num_img]
            etiqueta = f"{PREFIJO_VINETA}_{num_img:0{DIGITOS_VINETA}d}_p{sub_idx}"
            vinetas.append(etiqueta)
        else:
            buf.append(linea.strip())

    b = _limpiar_bloque_sep(buf)
    if vinetas:
        if b:
            bloques.append(b)
        else:
            vacios.append(vinetas[-1])
    elif b:
        previo.append(b)

    return vinetas, previo + bloques, vacios, bool(previo)


def guardar_lista_txt(ruta, elementos):
    os.makedirs(os.path.dirname(ruta), exist_ok=True)
    with open(ruta, "w", encoding="utf-8", newline="\n") as f:
        if elementos:
            f.write(("\n" * (LINEAS_EN_BLANCO_SEP + 1)).join(elementos) + "\n")
        else:
            f.write("")
        f.flush()
        os.fsync(f.fileno())


def guardar_guion_txt(texto_guion, nombre_proyecto):
    nombre_limpio = sanear_nombre(nombre_proyecto)
    os.makedirs(CARPETA_GUIONES, exist_ok=True)
    ruta_guion = os.path.join(CARPETA_GUIONES, f"{nombre_limpio}.txt")
    with open(ruta_guion, "w", encoding="utf-8", newline="\n") as f:
        f.write(normalizar_texto_guion(texto_guion) + "\n")
        f.flush()
        os.fsync(f.fileno())
    return ruta_guion


def ejecutar_separador_archivos(texto_guion, nombre_proyecto):
    nombre_limpio = sanear_nombre(nombre_proyecto)
    vinetas, bloques, vacios, _previo = separar_guion_en_dos_listas(texto_guion)
    ruta_vinetas = os.path.join(CARPETA_SALIDA_GUI, SUB_VINETAS, f"{nombre_limpio}.txt")
    ruta_dialogos = os.path.join(CARPETA_SALIDA_GUI, SUB_DIALOGOS, f"{nombre_limpio}.txt")
    if vinetas:
        guardar_lista_txt(ruta_vinetas, vinetas)
        guardar_lista_txt(ruta_dialogos, bloques)
    return ruta_vinetas, ruta_dialogos, vinetas, bloques, vacios


def _reemplazar_tartamudeo(match):
    signos_previos = match.group(1) or ""
    frag = match.group(2)
    palabra = match.group(3)
    if len(frag) == 1:
        m_sil = re.match(r"^([a-záéíóúüñA-ZÁÉÍÓÚÜÑ]+[aeiouáéíóúüñ])", palabra, re.IGNORECASE)
        if m_sil:
            silaba = m_sil.group(1)
            if frag.isupper():
                silaba = silaba.capitalize()
            return f"{signos_previos}{silaba}-{palabra}"
    return f"{signos_previos}{frag}-{palabra}"


def convertir_tartamudeo_en_texto(texto):
    if not texto:
        return ""
    return re.sub(
        r"(¿|¡)?\b([a-záéíóúüñA-ZÁÉÍÓÚÜÑ]{1,3})-([a-záéíóúüñA-ZÁÉÍÓÚÜÑ]{2,})",
        _reemplazar_tartamudeo,
        texto,
    )


def limpiar_bloque_para_tts(texto):
    """Limpia líneas vacías, rótulos o notas sueltas sin forzar ni quitar signos normales."""
    if not texto:
        return ""
    lineas_limpias = []
    for raw in texto.replace("\xa0", " ").splitlines():
        t = raw.replace("\r", "").strip()
        if not t or RE_ROTULO_SEP.match(t):
            continue
        if re.match(r"^\*?Nota de traducci[oó]n", t, re.IGNORECASE):
            continue
        t = re.sub(r"\*+\s*\([^)]*\)\s*\*+", " ", t)
        t = re.sub(r"\([^)]*\)", " ", t)
        t = re.sub(r"^[-*•–—]+\s*", "", t)
        t = t.replace("«", "").replace("»", "").replace("“", '"').replace("”", '"').replace("~", "")
        t = t.replace("*", "").strip()
        if t:
            lineas_limpias.append(t)

    unido = " ".join(lineas_limpias).strip()
    if not unido:
        return ""
    unido = convertir_tartamudeo_en_texto(unido)
    unido = re.sub(r"([a-záéíóúüñA-ZÁÉÍÓÚÜÑ])\1{4,}", r"\1\1\1\1", unido)
    return re.sub(r"\s+", " ", unido).strip()


def extraer_numero_de_nombre(nombre):
    base = os.path.splitext(nombre or "")[0]
    m_img = re.search(r"(?:vi[nñ]eta|im[aá]gen(?:es)?|panel|cuadro)[_\s-]*(\d+)", base, re.IGNORECASE)
    if m_img:
        return int(m_img.group(1))
    m_num = re.search(r"(\d+)", base)
    return int(m_num.group(1)) if m_num else None


def leer_tareas_desde_archivos_guardados(ruta_vinetas, ruta_dialogos, carpeta_out):
    if not os.path.isfile(ruta_dialogos):
        return [], {}, {}
    contenido_dialogos = leer_texto_seguro(ruta_dialogos)
    bloques_guardados = [
        b.strip() for b in re.split(r"\r?\n\s*\r?\n", contenido_dialogos.strip()) if b.strip()
    ]
    vinetas_guardadas = []
    if os.path.isfile(ruta_vinetas):
        vinetas_guardadas = [ln.strip() for ln in leer_texto_seguro(ruta_vinetas).splitlines() if ln.strip()]

    tareas, textos_por_stem, textos_por_num = [], {}, {}
    for idx, bloque_raw in enumerate(bloques_guardados):
        texto_tts = limpiar_bloque_para_tts(bloque_raw)
        if not texto_tts:
            continue
        if idx < len(vinetas_guardadas):
            stem_vin = vinetas_guardadas[idx]
            num_img = extraer_numero_de_nombre(stem_vin) or (idx + 1)
        else:
            num_img = idx + 1
            stem_vin = f"{PREFIJO_VINETA}_{num_img:0{DIGITOS_VINETA}d}_p{idx + 1}"

        nombre_mp3 = f"{sanear_nombre(stem_vin)}.mp3"
        ruta_mp3 = os.path.join(carpeta_out, nombre_mp3) if carpeta_out else nombre_mp3
        textos_por_stem[stem_vin.lower()] = texto_tts
        textos_por_stem[normalizar_clave_stem(stem_vin)] = texto_tts
        textos_por_num[num_img] = texto_tts
        tareas.append((num_img, nombre_mp3, ruta_mp3, texto_tts))

    return tareas, textos_por_stem, textos_por_num


def renombrar_audios_con_txt_vinetas(carpeta_audios, ruta_txt_vinetas):
    if not carpeta_audios or not os.path.isdir(carpeta_audios):
        return 0, 0, "No existe la carpeta de audios."
    if not ruta_txt_vinetas or not os.path.isfile(ruta_txt_vinetas):
        return 0, 0, "No existe el archivo .txt de viñetas."
    try:
        nombres_destino = [ln.strip() for ln in leer_texto_seguro(ruta_txt_vinetas).splitlines() if ln.strip()]
    except Exception as e:
        return 0, 0, f"Error leyendo TXT: {e}"
    if not nombres_destino:
        return 0, 0, "El archivo de viñetas está vacío."

    audios = sorted(
        (
            a for a in os.listdir(carpeta_audios)
            if a.lower().endswith(".mp3") and os.path.isfile(os.path.join(carpeta_audios, a))
        ),
        key=clave_natural,
    )
    if not audios:
        return 0, 0, "No hay archivos .mp3 en la carpeta."

    pares = list(zip(
        audios,
        [f"{sanear_nombre(n)}.mp3" for n in nombres_destino],
    ))
    temporales, ok = [], 0
    for idx, (viejo, nuevo) in enumerate(pares):
        ruta_vieja = os.path.join(carpeta_audios, viejo)
        ruta_final = os.path.join(carpeta_audios, nuevo)
        if os.path.abspath(ruta_vieja) == os.path.abspath(ruta_final):
            ok += 1
            continue
        ruta_tmp = os.path.join(carpeta_audios, f"__tmp_ren_{idx}_{viejo}")
        try:
            os.rename(ruta_vieja, ruta_tmp)
            temporales.append((ruta_tmp, ruta_final))
        except OSError:
            pass

    for ruta_tmp, ruta_final in temporales:
        try:
            if os.path.exists(ruta_final):
                os.remove(ruta_final)
            os.rename(ruta_tmp, ruta_final)
            ok += 1
        except OSError:
            pass

    return ok, len(pares), f"Renombrados {ok}/{len(pares)} según {os.path.basename(ruta_txt_vinetas)}"


def leer_dimensiones_rapidas(ruta_img):
    try:
        with open(ruta_img, "rb") as f:
            cab = f.read(32)
            if len(cab) >= 24 and cab[:8] == b"\x89PNG\r\n\x1a\n":
                w, h = struct.unpack(">II", cab[16:24])
                if w > 0 and h > 0:
                    return int(w), int(h)
            if len(cab) >= 16 and cab[:4] == b"RIFF" and cab[8:12] == b"WEBP":
                chunk = cab[12:16]
                if chunk == b"VP8X" and len(cab) >= 30:
                    w = 1 + int.from_bytes(cab[24:27], "little")
                    h = 1 + int.from_bytes(cab[27:30], "little")
                    if w > 0 and h > 0:
                        return int(w), int(h)
                elif chunk == b"VP8L" and len(cab) >= 25 and cab[20] == 0x2F:
                    bits = int.from_bytes(cab[21:25], "little")
                    w = 1 + (bits & 0x3FFF)
                    h = 1 + ((bits >> 14) & 0x3FFF)
                    if w > 0 and h > 0:
                        return int(w), int(h)
                elif chunk == b"VP8 " and len(cab) >= 30:
                    if cab[23:26] == b"\x9d\x01\x2a":
                        w_raw, h_raw = struct.unpack("<HH", cab[26:30])
                        w = w_raw & 0x3FFF
                        h = h_raw & 0x3FFF
                        if w > 0 and h > 0:
                            return int(w), int(h)
            if len(cab) >= 2 and cab[:2] == b"\xff\xd8":
                f.seek(2)
                while True:
                    marcador = f.read(2)
                    if len(marcador) < 2 or marcador[0] != 0xFF:
                        break
                    m = marcador[1]
                    if m in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                        f.read(3)
                        dim = f.read(4)
                        if len(dim) == 4:
                            h, w = struct.unpack(">HH", dim)
                            if w > 0 and h > 0:
                                return int(w), int(h)
                        break
                    if m in (0xD8, 0xD9, 0x01) or (0xD0 <= m <= 0xD7):
                        continue
                    tam_b = f.read(2)
                    if len(tam_b) < 2:
                        break
                    tam = struct.unpack(">H", tam_b)[0]
                    if tam < 2:
                        break
                    f.seek(tam - 2, os.SEEK_CUR)
            if len(cab) >= 26 and cab[:2] == b"BM":
                w, h = struct.unpack("<ii", cab[18:26])
                if w > 0 and abs(h) > 0:
                    return int(w), int(abs(h))
    except Exception:
        pass
    return None, None


def verificar_acceso_almacenamiento():
    try:
        if os.path.isdir(RUTA_MANGAS):
            _ = os.listdir(RUTA_MANGAS)
            return True
        if os.path.isdir(MEMORIA_INTERNA):
            _ = os.listdir(MEMORIA_INTERNA)
            return True
    except PermissionError:
        return False
    except Exception:
        pass
    return os.path.isdir(RUTA_MANGAS)


def abrir_ajustes_permisos_android():
    if platform.system().lower() == "linux" and os.path.exists("/system/bin/am"):
        for cmd in (
            ["am", "start", "-a", "android.settings.MANAGE_APP_ALL_FILES_ACCESS_PERMISSION", "-d", "package:com.comicstudio.app"],
            ["am", "start", "-a", "android.settings.APPLICATION_DETAILS_SETTINGS", "-d", "package:com.comicstudio.app"],
            ["am", "start", "-a", "android.settings.MANAGE_ALL_FILES_ACCESS_PERMISSION"],
        ):
            try:
                res = subprocess.run(cmd, capture_output=True, text=True, timeout=3)
                if res.returncode == 0:
                    return True
            except Exception:
                continue
    return False


def listar_contenido_carpeta(ruta_carpeta):
    subcarpetas, archivos_txt = [], []
    if not ruta_carpeta or not os.path.isdir(ruta_carpeta):
        return subcarpetas, archivos_txt
    try:
        for nombre in os.listdir(ruta_carpeta):
            ruta_full = os.path.join(ruta_carpeta, nombre)
            if os.path.isdir(ruta_full):
                subcarpetas.append(nombre)
            elif os.path.isfile(ruta_full) and nombre.lower().endswith(".txt"):
                archivos_txt.append(ruta_full)
    except Exception:
        pass
    subcarpetas.sort(key=clave_natural)
    archivos_txt.sort(key=lambda r: os.path.getmtime(r) if os.path.exists(r) else 0.0, reverse=True)
    return subcarpetas, archivos_txt


def listar_nombres_reutilizables():
    nombres, vistos = [], set()
    for carpeta_scan in (RUTA_MANGAS, CARPETA_AUDIOS_BASE, CARPETA_GUIONES):
        if os.path.isdir(carpeta_scan):
            try:
                for d in sorted(os.listdir(carpeta_scan), key=clave_natural):
                    if d in ("audios_generados", "guiones", "Salida", "OCR"):
                        continue
                    full = os.path.join(carpeta_scan, d)
                    if os.path.isdir(full) and d not in vistos:
                        vistos.add(d)
                        nombres.append(d)
                    elif os.path.isfile(full) and d.lower().endswith(".txt"):
                        base = os.path.splitext(d)[0].strip()
                        if base and base not in vistos:
                            vistos.add(base)
                            nombres.append(base)
            except Exception:
                pass
    return nombres


def listar_subcarpetas_mangas(ruta):
    if not ruta or not os.path.exists(ruta):
        return []
    try:
        return sorted(
            [
                d for d in os.listdir(ruta)
                if os.path.isdir(os.path.join(ruta, d)) and d not in ("audios_generados", "guiones")
            ],
            key=clave_natural,
        )
    except Exception:
        return []


def listar_carpetas_de_audios():
    if not os.path.exists(CARPETA_AUDIOS_BASE):
        return []
    try:
        return sorted(
            [d for d in os.listdir(CARPETA_AUDIOS_BASE) if os.path.isdir(os.path.join(CARPETA_AUDIOS_BASE, d))],
            key=clave_natural,
        )
    except Exception:
        return []


def buscar_carpeta_audio_coincidente(carpeta_imagenes):
    if not carpeta_imagenes:
        return None
    nombre_base = os.path.basename(os.path.normpath(carpeta_imagenes))
    if not nombre_base:
        return None
    for cand in (
        os.path.join(CARPETA_AUDIOS_BASE, nombre_base),
        os.path.join(CARPETA_AUDIOS_BASE, sanear_nombre(nombre_base)),
    ):
        if os.path.isdir(cand):
            return cand
    if os.path.isdir(CARPETA_AUDIOS_BASE):
        try:
            objetivo = nombre_base.strip().lower()
            objetivo_san = sanear_nombre(nombre_base).lower()
            for d in os.listdir(CARPETA_AUDIOS_BASE):
                ruta_d = os.path.join(CARPETA_AUDIOS_BASE, d)
                if os.path.isdir(ruta_d) and d.strip().lower() in (objetivo, objetivo_san):
                    return ruta_d
        except Exception:
            pass
    return None


def listar_imagenes(carpeta):
    if not carpeta or not os.path.exists(carpeta):
        return []
    try:
        imgs = [
            f for f in os.listdir(carpeta)
            if os.path.isfile(os.path.join(carpeta, f)) and f.lower().endswith(EXTENSIONES_IMG)
        ]
        imgs.sort(
            key=lambda f: (
                (0, extraer_numero_de_nombre(f), clave_natural(f))
                if extraer_numero_de_nombre(f) is not None
                else (1, 0, clave_natural(f))
            )
        )
        return [os.path.join(carpeta, f) for f in imgs]
    except Exception:
        return []


def cargar_mapa_audios_por_nombre(carpeta_audio):
    """Devuelve (por_stem, por_lista_num) conservando múltiples audios por imagen."""
    por_stem = {}
    por_lista_num = {}
    if not carpeta_audio or not os.path.exists(carpeta_audio):
        return por_stem, por_lista_num
    try:
        archivos = sorted(
            [
                f for f in os.listdir(carpeta_audio)
                if os.path.isfile(os.path.join(carpeta_audio, f)) and f.lower().endswith(EXTENSIONES_AUD)
            ],
            key=clave_natural,
        )
        for f in archivos:
            ruta = os.path.join(carpeta_audio, f)
            stem_raw = os.path.splitext(f)[0].strip().lower()
            stem_norm = normalizar_clave_stem(stem_raw)
            if stem_raw and stem_raw not in por_stem:
                por_stem[stem_raw] = ruta
            if stem_norm and stem_norm not in por_stem:
                por_stem[stem_norm] = ruta
            num = extraer_numero_de_nombre(f)
            if num is not None:
                por_lista_num.setdefault(num, []).append(ruta)
    except Exception:
        pass
    return por_stem, por_lista_num


# ================= FUNCIÓN INDEPENDIENTE DE OCR (ORDEN DE GLOBOS + TXT) =================
def _preparar_imagen_ocr_en_memoria(ruta_img):
    """Carga y normaliza una imagen en memoria usando Pillow si está disponible."""
    if not HAS_PIL or PILImage is None:
        return None
    try:
        with PILImage.open(ruta_img) as img:
            if img.mode not in ("RGB", "L"):
                img = img.convert("RGB")
            return img.copy()
    except Exception:
        return None


def ordenar_bloques_comic(bloques_detectados, sentido="manga", tolerancia_y=45.0):
    """
    Ordena globos/bloques detectados aunque no estén exactamente a la misma altura.
    Cada elemento en bloques_detectados puede ser:
      - dict con claves {"texto": str, "x": float, "y": float, "w": float, "h": float}
      - o tupla/lista (texto, x, y[, w, h])
    sentido: "manga" (derecha -> izquierda dentro de la misma franja/cercanía)
             o "comic" (izquierda -> derecha dentro de la misma franja/cercanía).
    """
    normalizados = []
    for item in bloques_detectados or []:
        if isinstance(item, dict):
            txt = " ".join(str(item.get("texto", "")).split()).strip()
            if not txt:
                continue
            x = float(item.get("x", 0.0))
            y = float(item.get("y", 0.0))
            w = float(item.get("w", 0.0))
            h = float(item.get("h", 0.0))
        elif isinstance(item, (list, tuple)) and len(item) >= 3:
            txt = " ".join(str(item[0]).split()).strip()
            if not txt:
                continue
            x = float(item[1])
            y = float(item[2])
            w = float(item[3]) if len(item) > 3 and item[3] is not None else 0.0
            h = float(item[4]) if len(item) > 4 and item[4] is not None else 0.0
        else:
            continue
        normalizados.append({
            "texto": txt,
            "x": x,
            "y": y,
            "cx": x + (w * 0.5),
            "cy": y + (h * 0.5),
        })

    if not normalizados:
        return []

    por_arriba = sorted(normalizados, key=lambda b: (b["cy"], b["cx"]))
    franjas = []
    for bloque in por_arriba:
        colocado = False
        for franja in franjas:
            ref_y = sum(b["cy"] for b in franja) / len(franja)
            if abs(bloque["cy"] - ref_y) <= tolerancia_y:
                franja.append(bloque)
                colocado = True
                break
        if not colocado:
            franjas.append([bloque])

    es_manga = (sentido or "manga").strip().lower() == "manga"
    ordenados = []
    for franja in franjas:
        franja_ordenada = sorted(
            franja,
            key=lambda b: (-b["cx"], b["cy"]) if es_manga else (b["cx"], b["cy"]),
        )
        ordenados.extend(franja_ordenada)

    return ordenados


def _extraer_bloques_ocr_imagen(ruta_img, sentido="manga", tolerancia_y=45.0):
    """
    Extrae bloques ordenados de una imagen.
    Devuelve (bloques_ordenados, aviso_motor).
    """
    _img_mem = _preparar_imagen_ocr_en_memoria(ruta_img)
    # Punto de conexión para motor OCR local sin conexión:
    # Si en el futuro se agrega un motor nativo/Python compatible con 32 y 64 bits,
    # se invoca aquí y se pasa por ordenar_bloques_comic(..., sentido=sentido, tolerancia_y=tolerancia_y).
    bloques_crudos = []
    bloques_ordenados = ordenar_bloques_comic(bloques_crudos, sentido=sentido, tolerancia_y=tolerancia_y)
    aviso = (
        "Motor OCR local aún no instalado en este APK (Pillow listo en memoria). "
        "Se generó la estructura del .txt para validar carpetas y orden."
    )
    return bloques_ordenados, aviso


def ejecutar_ocr_carpeta_manga(carpeta_imagenes, sentido="manga", tolerancia_y=45.0, on_progreso=None):
    """
    Función independiente de OCR:
    - Toma una carpeta dentro de la ruta de mangas.
    - Recorre sus imágenes en orden.
    - Ordena los globos de texto detectados por imagen según posición y sentido ('manga' o 'comic').
    - Guarda un archivo .txt en CARPETA_OCR_SALIDA y dentro de la carpeta elegida.
    - Devuelve (ruta_txt_guardado, lista_ordenada_dialogos, texto_formato_guion, resumen_msg).
    """
    if not carpeta_imagenes or not os.path.isdir(carpeta_imagenes):
        return None, [], "", "Carpeta de imágenes no válida."

    imagenes = listar_imagenes(carpeta_imagenes)
    if not imagenes:
        return None, [], "", f"No se encontraron imágenes en {os.path.basename(os.path.normpath(carpeta_imagenes))}."

    nombre_carp = sanear_nombre(os.path.basename(os.path.normpath(carpeta_imagenes)))
    os.makedirs(CARPETA_OCR_SALIDA, exist_ok=True)
    ruta_txt_guiones = os.path.join(CARPETA_OCR_SALIDA, f"{nombre_carp}_ocr.txt")
    ruta_txt_local = os.path.join(carpeta_imagenes, f"{nombre_carp}_ocr.txt")

    lista_ordenada_tts = []
    lineas_txt = [
        f"# OCR: {nombre_carp}",
        f"# Sentido: {'Manga (derecha -> izquierda)' if sentido == 'manga' else 'Cómic (izquierda -> derecha)'}",
        "",
    ]
    aviso_motor = ""
    total_imgs = len(imagenes)

    for idx_img, ruta_img in enumerate(imagenes):
        num_img = extraer_numero_de_nombre(os.path.basename(ruta_img)) or (idx_img + 1)
        bloques, aviso = _extraer_bloques_ocr_imagen(ruta_img, sentido=sentido, tolerancia_y=tolerancia_y)
        if aviso and not aviso_motor:
            aviso_motor = aviso

        lineas_txt.append(f"Imagen {num_img}")
        if bloques:
            for pos_globo, blk in enumerate(bloques, start=1):
                txt_limpio = limpiar_bloque_para_tts(blk["texto"]) or blk["texto"]
                lineas_txt.append(f"{pos_globo}. {txt_limpio}")
                lista_ordenada_tts.append(txt_limpio)
        else:
            lineas_txt.append("(Sin texto detectado)")
        lineas_txt.append("")

        if callable(on_progreso):
            on_progreso(idx_img + 1, total_imgs, os.path.basename(ruta_img))

    texto_final = "\n".join(lineas_txt).strip() + "\n"
    for destino in (ruta_txt_guiones, ruta_txt_local):
        try:
            with open(destino, "w", encoding="utf-8", newline="\n") as f:
                f.write(texto_final)
                f.flush()
                os.fsync(f.fileno())
        except Exception:
            pass

    resumen = (
        f"OCR [{nombre_carp}]: {total_imgs} imgs • {len(lista_ordenada_tts)} globos ordenados • "
        f"Guardado en {os.path.basename(ruta_txt_guiones)}"
    )
    if aviso_motor:
        resumen = f"{resumen} | {aviso_motor}"

    return ruta_txt_guiones, lista_ordenada_tts, texto_final, resumen


async def _generar_lote_mp3_concurrente(tareas, voz, on_progreso, concurrencia=3):
    semaforo = asyncio.Semaphore(concurrencia)
    total = len(tareas)
    estado = {"paso": 0, "ok": 0, "err": 0}
    lock = asyncio.Lock()

    async def _procesar_uno(item):
        num_img, nombre_mp3, ruta_mp3, texto_tts = item
        exito = False
        async with semaforo:
            for intento in range(2):
                try:
                    comunicador = edge_tts.Communicate(texto_tts, voz)
                    await comunicador.save(ruta_mp3)
                    if os.path.exists(ruta_mp3) and os.path.getsize(ruta_mp3) > 0:
                        exito = True
                        break
                except Exception as e:
                    if intento == 1:
                        print(f"Error en {nombre_mp3} (img {num_img}): {e}")
                    await asyncio.sleep(0.4)

        async with lock:
            estado["paso"] += 1
            if exito:
                estado["ok"] += 1
            else:
                estado["err"] += 1
            on_progreso(estado["paso"], total, estado["ok"], estado["err"])

    await asyncio.gather(*(_procesar_uno(t) for t in tareas))
    return estado["ok"], estado["err"]


# ================= APLICACIÓN PRINCIPAL =================
def main(page: ft.Page):
    page.title = "Cómic Studio Unificado"
    page.bgcolor = ft.Colors.BLACK
    page.padding = 0

    center_align = _alineacion_centro()

    state = {
        "generando": False,
        "ocr_corriendo": False,
        "carpeta_ocr_actual": None,
        "sentido_ocr": "manga",
        "lista_ocr_ordenada": [],
        "ruta_explorador": CARPETA_GUIONES,
        "lista_etiquetas_guion": [],
        "ruta_base": RUTA_MANGAS if os.path.isdir(RUTA_MANGAS) else MEMORIA_INTERNA,
        "imagenes": [],
        "dimensiones_orig": [],
        "alturas_imgs": [],
        "posiciones_y_top": [],
        "offset_actual_px": 0.0,
        "audios_por_stem": {},
        "audios_por_num": {},
        "textos_por_stem": {},
        "textos_por_num": {},
        "carpeta_audio_actual": None,
        "modo_estricto_nombre": False,
        "auto_modo": False,
        "pausado_manual": False,
        "silenciado": False,
        "botones_visibles": True,
        "pantalla_completa": False,
        "indice_actual": 0,
        "vel_comic_px": VEL_COMIC_PX_SEG["Leve"],
        "factor_larga": FACTOR_LARGA["Leve"],
        "segundos_quieta_arriba": 1.0,
        "segundos_quieta_centro": 0.5,
        "segundos_quieta_abajo": 0.5,
        "segundos_sin_audio": 3.5,
        "segundos_post_audio": 1.5,
        "pasos_larga": ["abajo"],
        "repeticiones_larga": 1,
        "stop_loop": threading.Event(),
        "activo_id": 0,
    }

    audio_player = None
    if HAS_FLET_AUDIO and fta is not None:
        try:
            audio_player = fta.Audio(
                src="",
                autoplay=False,
                volume=1.0,
            )
            if hasattr(page, "services") and isinstance(page.services, list):
                page.services.append(audio_player)
            else:
                page.overlay.append(audio_player)
        except Exception:
            audio_player = None

    def safe_update():
        try:
            page.update()
        except Exception:
            pass

    def run_coro_seguro(coro):
        if not inspect.iscoroutine(coro):
            return
        try:
            if hasattr(page, "run_task"):
                async def _wrapper():
                    await coro

                page.run_task(_wrapper)
        except Exception:
            pass

    def ui_call(fn, do_update=True):
        def _run():
            try:
                fn()
                if do_update:
                    safe_update()
            except Exception:
                pass

        try:
            if hasattr(page, "run_task"):
                async def _coro():
                    _run()

                page.run_task(_coro)
            else:
                _run()
        except Exception:
            _run()

    def ancho_util_pantalla():
        w = getattr(page, "width", None) or 390
        if state["pantalla_completa"]:
            return max(320.0, float(w))
        return max(320.0, float(w) - 8.0)

    def alto_util_pantalla():
        h = getattr(page, "height", None) or 760
        if state["pantalla_completa"]:
            return max(300.0, float(h))
        return max(260.0, float(h) - 120.0)

    def recalcular_alturas_y_posiciones():
        ancho = ancho_util_pantalla()
        alturas, posiciones, acum = [], [], 0.0
        for idx, _r in enumerate(state["imagenes"]):
            w_o, h_o = state["dimensiones_orig"][idx] if idx < len(state["dimensiones_orig"]) else (None, None)
            if w_o and h_o and w_o > 0:
                h_px = max(120.0, ancho * (h_o / float(w_o)))
            else:
                h_px = max(240.0, ancho * 2.2)
            alturas.append(h_px)
            posiciones.append(acum)
            acum += h_px
        state["alturas_imgs"] = alturas
        state["posiciones_y_top"] = posiciones

    def detectar_indice_visible():
        total = len(state["imagenes"])
        if total == 0:
            return 0
        posiciones = state["posiciones_y_top"]
        if not posiciones:
            return max(0, min(total - 1, state["indice_actual"]))
        off = float(state["offset_actual_px"]) + (alto_util_pantalla() * 0.25)
        elegido = 0
        for i, y_top in enumerate(posiciones):
            if off >= y_top:
                elegido = i
            else:
                break
        return max(0, min(total - 1, elegido))

    def _limitar_offset(off_px):
        total_h = sum(state["alturas_imgs"]) if state["alturas_imgs"] else 0.0
        max_off = max(0.0, total_h - alto_util_pantalla())
        return max(0.0, min(max_off, float(off_px)))

    def _fijar_scroll_directo(off_px):
        off = _limitar_offset(off_px)
        state["offset_actual_px"] = off
        try:
            if hasattr(columna_vinetas, "scroll_to"):
                res = columna_vinetas.scroll_to(offset=off, duration=0)
                run_coro_seguro(res)
        except Exception:
            pass

    def reproducir_audio_archivo(ruta_mp3):
        if not ruta_mp3 or not os.path.isfile(ruta_mp3):
            return
        if audio_player is None:
            return
        try:
            audio_player.src = ruta_mp3
            audio_player.volume = 0.0 if state["silenciado"] else 1.0
            if hasattr(audio_player, "play"):
                res = audio_player.play()
                run_coro_seguro(res)
            safe_update()
        except Exception:
            pass

    def detener_audio():
        if audio_player is None:
            return
        try:
            if hasattr(audio_player, "stop"):
                res = audio_player.stop()
                run_coro_seguro(res)
        except Exception:
            pass

    def pausar_o_reanudar_audio(pausar):
        if audio_player is None:
            return
        try:
            if pausar and hasattr(audio_player, "pause"):
                res = audio_player.pause()
                run_coro_seguro(res)
            elif (not pausar) and hasattr(audio_player, "resume"):
                res = audio_player.resume()
                run_coro_seguro(res)
            elif (not pausar) and hasattr(audio_player, "play"):
                res = audio_player.play()
                run_coro_seguro(res)
        except Exception:
            pass

    def resolver_audios_vineta(idx):
        """Devuelve una lista ordenada de rutas .mp3 correspondientes a la imagen idx."""
        if not (0 <= idx < len(state["imagenes"])):
            return []
        nom = os.path.basename(state["imagenes"][idx])
        stem_raw = os.path.splitext(nom)[0].strip().lower()
        stem_norm = normalizar_clave_stem(stem_raw)
        num = extraer_numero_de_nombre(nom)

        if state["modo_estricto_nombre"]:
            ruta = state["audios_por_stem"].get(stem_raw) or state["audios_por_stem"].get(stem_norm)
            return [ruta] if (ruta and os.path.isfile(ruta)) else []

        if num is not None and num in state["audios_por_num"]:
            rutas = [r for r in state["audios_por_num"][num] if r and os.path.isfile(r)]
            if rutas:
                return rutas

        ruta = state["audios_por_stem"].get(stem_raw) or state["audios_por_stem"].get(stem_norm)
        return [ruta] if (ruta and os.path.isfile(ruta)) else []

    def duracion_para_audios(rutas_mp3, idx):
        if rutas_mp3:
            total_s = 0.0
            for i_a, r_mp3 in enumerate(rutas_mp3):
                total_s += duracion_mp3_segundos(r_mp3)
                if i_a + 1 < len(rutas_mp3):
                    total_s += 0.45
            return total_s

        texto = ""
        if 0 <= idx < len(state["imagenes"]):
            base = os.path.splitext(os.path.basename(state["imagenes"][idx]))[0].strip().lower()
            norm = normalizar_clave_stem(base)
            num = extraer_numero_de_nombre(base)
            texto = state["textos_por_stem"].get(base) or state["textos_por_stem"].get(norm) or ""
            if not texto and num is not None:
                texto = state["textos_por_num"].get(num, "")
        if texto:
            palabras = max(1, len(texto.split()))
            return max(2.0, min(35.0, palabras / 2.4))
        return state["segundos_sin_audio"]

    # ---------- CONTROLES VISTA 1 ----------
    spinner_nombres = ft.Dropdown(
        value="comic_cap_1",
        options=[ft.dropdown.Option("comic_cap_1")],
        expand=True,
        text_size=12,
    )
    txt_carpeta = ft.TextField(value="comic_cap_1", expand=True, text_size=13)
    spinner_voz = ft.Dropdown(
        value=VOCES_DISPONIBLES[0],
        options=[ft.dropdown.Option(v) for v in VOCES_DISPONIBLES],
        expand=True,
        text_size=12,
    )
    txt_guion = ft.TextField(
        value="",
        hint_text="Pega o escribe aquí tu guion con 'Imagen 1', 'Imagen 3'... Se guarda como .txt, separa en 2 TXT y genera audios MP3.",
        multiline=True,
        min_lines=6,
        max_lines=10,
        expand=True,
        text_size=13,
    )
    barra_progreso = ft.ProgressBar(value=0, height=10)
    lbl_gen_estado = ft.Text(
        "Listo" if HAS_EDGE_TTS else "edge-tts no instalado en este entorno",
        color=ft.Colors.WHITE,
        size=12,
    )
    btn_generar = ft.Button(
        "TODO EN UNO: Guardar TXT + 2 TXT -> Generar Audios",
        bgcolor=ft.Colors.GREEN_700,
        color=ft.Colors.WHITE,
    )

    # ---------- CONTROLES VISTA 3 (OCR INDEPENDIENTE) ----------
    lbl_ocr_carpeta = ft.Text(
        f"Carpeta mangas: {state['ruta_base']}",
        color=ft.Colors.WHITE,
        size=11,
    )
    dd_ocr_carpeta = ft.Dropdown(
        value="",
        options=[],
        expand=True,
        text_size=12,
    )
    dd_ocr_sentido = ft.Dropdown(
        label="Sentido de globos",
        value="manga",
        options=[
            ft.dropdown.Option("manga", "Manga (derecha → izquierda)"),
            ft.dropdown.Option("comic", "Cómic (izquierda → derecha)"),
        ],
        expand=True,
        text_size=12,
    )
    txt_ocr_resultado = ft.TextField(
        value="",
        hint_text="Aquí aparecerá el texto ordenado por imagen y globo (1., 2., 3...) y se guardará como .txt...",
        multiline=True,
        min_lines=7,
        max_lines=12,
        expand=True,
        text_size=12,
    )
    lbl_ocr_estado = ft.Text(
        "Elige una carpeta de imágenes dentro de Mangas y ejecuta OCR.",
        color=ft.Colors.WHITE,
        size=12,
    )

    def refrescar_carpetas_ocr(seleccionar=None):
        subs = listar_subcarpetas_mangas(state["ruta_base"])
        opciones = subs if subs else ["(Esta carpeta)"]
        dd_ocr_carpeta.options = [ft.dropdown.Option(o) for o in opciones]
        if seleccionar and seleccionar in opciones:
            dd_ocr_carpeta.value = seleccionar
        elif dd_ocr_carpeta.value not in opciones:
            dd_ocr_carpeta.value = opciones[0]
        lbl_ocr_carpeta.value = f"Base: {state['ruta_base']}"

    def _obtener_ruta_ocr_seleccionada():
        elegida = dd_ocr_carpeta.value
        if not elegida or elegida == "(Esta carpeta)":
            return state["ruta_base"]
        return os.path.join(state["ruta_base"], elegida)

    def iniciar_ocr_carpeta(_e=None):
        if state["ocr_corriendo"]:
            return
        carpeta_sel = _obtener_ruta_ocr_seleccionada()
        if not os.path.isdir(carpeta_sel):
            lbl_ocr_estado.value = "No existe la carpeta seleccionada."
            safe_update()
            return

        sentido = dd_ocr_sentido.value or "manga"
        state["sentido_ocr"] = sentido
        state["carpeta_ocr_actual"] = carpeta_sel
        state["ocr_corriendo"] = True
        lbl_ocr_estado.value = f"Analizando carpeta {os.path.basename(os.path.normpath(carpeta_sel))}..."
        safe_update()

        def _worker_ocr():
            def _prog(act, tot, nom_img):
                ui_call(lambda: setattr(lbl_ocr_estado, "value", f"OCR {act}/{tot}: {nom_img}"))

            ruta_txt, lista_tts, texto_guion_ocr, msg = ejecutar_ocr_carpeta_manga(
                carpeta_sel,
                sentido=sentido,
                tolerancia_y=45.0,
                on_progreso=_prog,
            )

            def _listo():
                state["ocr_corriendo"] = False
                state["lista_ocr_ordenada"] = lista_tts
                txt_ocr_resultado.value = texto_guion_ocr
                lbl_ocr_estado.value = msg
                if ruta_txt:
                    refrescar_nombres(seleccionar=os.path.basename(os.path.normpath(carpeta_sel)))

            ui_call(_listo)

        threading.Thread(target=_worker_ocr, daemon=True).start()

    def pasar_ocr_a_guion_y_audios(_e=None):
        contenido = normalizar_texto_guion(txt_ocr_resultado.value or "")
        if not contenido:
            lbl_ocr_estado.value = "Primero ejecuta el OCR para obtener texto ordenado."
            safe_update()
            return
        nombre_proy = sanear_nombre(
            os.path.basename(os.path.normpath(state["carpeta_ocr_actual"] or txt_carpeta.value or "comic_cap_1"))
        )
        txt_carpeta.value = nombre_proy
        txt_guion.value = contenido
        vinetas, _b, _v, _p = separar_guion_en_dos_listas(contenido)
        state["lista_etiquetas_guion"] = vinetas
        try:
            guardar_guion_txt(contenido, nombre_proy)
        except Exception:
            pass
        refrescar_nombres(seleccionar=nombre_proy)
        lbl_gen_estado.value = f"OCR pasado a Guion [{nombre_proy}] ({len(vinetas)} bloques listos para audios)"
        _ir_a_tab(0)

    # ---------- CONTROLES VISTA 2 (OVERLAY SOBRE IMAGEN) ----------
    columna_vinetas = ft.Column(
        scroll=ft.ScrollMode.AUTO,
        spacing=0,
        top=0,
        left=0,
        right=0,
        bottom=0,
    )
    lbl_estado = ft.Text("0 imgs", color=ft.Colors.WHITE, size=11)
    lbl_info_vineta = ft.Text("Toca 'Imágenes' para elegir carpeta", color=ft.Colors.WHITE, size=11)

    btn_pausar = ft.Button("Pausar", bgcolor=ft.Colors.with_opacity(0.85, ft.Colors.AMBER_800), color=ft.Colors.WHITE)
    btn_silenciar = ft.Button("Silenciar", bgcolor=ft.Colors.with_opacity(0.82, ft.Colors.BLACK), color=ft.Colors.WHITE)
    btn_repetir = ft.Button("Repetir", bgcolor=ft.Colors.with_opacity(0.85, ft.Colors.BLUE_700), color=ft.Colors.WHITE)
    btn_auto = ft.Button("Auto: OFF", bgcolor=ft.Colors.with_opacity(0.88, ft.Colors.GREEN_700), color=ft.Colors.WHITE)
    btn_pc = ft.Button("P.C.", bgcolor=ft.Colors.with_opacity(0.85, ft.Colors.INDIGO_700), color=ft.Colors.WHITE)
    btn_ocultar = ft.Button("Ocultar", bgcolor=ft.Colors.with_opacity(0.75, ft.Colors.BLACK), color=ft.Colors.WHITE)
    btn_volver_guion = ft.Button("Guion", bgcolor=ft.Colors.with_opacity(0.85, ft.Colors.TEAL_700), color=ft.Colors.WHITE)

    btn_prev_flotante = ft.Container(
        content=ft.Text("<", color=ft.Colors.WHITE, size=18, weight=ft.FontWeight.BOLD),
        width=36,
        height=48,
        alignment=center_align,
        bgcolor=ft.Colors.with_opacity(0.28, ft.Colors.BLACK),
        border_radius=8,
        left=6,
        top=260,
    )
    btn_next_flotante = ft.Container(
        content=ft.Text(">", color=ft.Colors.WHITE, size=18, weight=ft.FontWeight.BOLD),
        width=36,
        height=48,
        alignment=center_align,
        bgcolor=ft.Colors.with_opacity(0.28, ft.Colors.BLACK),
        border_radius=8,
        right=6,
        top=260,
    )
    btn_ver_flotante = ft.Container(
        content=ft.Text("Ver", color=ft.Colors.WHITE, size=11, weight=ft.FontWeight.BOLD),
        padding=_padding_simetrico(10, 6),
        bgcolor=ft.Colors.with_opacity(0.45, ft.Colors.BLACK),
        border_radius=8,
        left=8,
        bottom=10,
        visible=False,
    )
    btn_salir_pc_flotante = ft.Container(
        content=ft.Text("Salir P.C.", color=ft.Colors.WHITE, size=11, weight=ft.FontWeight.BOLD),
        padding=_padding_simetrico(10, 6),
        bgcolor=ft.Colors.with_opacity(0.45, ft.Colors.BLACK),
        border_radius=8,
        right=8,
        bottom=10,
        visible=False,
    )

    panel_controles_inferior = ft.Container(
        left=8,
        right=8,
        bottom=8,
        padding=6,
        border_radius=10,
        bgcolor=ft.Colors.with_opacity(0.65, ft.Colors.BLACK),
        content=ft.Column(
            spacing=4,
            tight=True,
            controls=[
                lbl_info_vineta,
                ft.Row([btn_pausar, btn_silenciar, btn_repetir, btn_volver_guion], spacing=4, wrap=True),
                ft.Row([btn_auto, btn_pc, btn_ocultar], spacing=4, wrap=True),
            ],
        ),
    )

    barra_flotante_superior = ft.Container(
        left=6,
        right=6,
        top=6,
        padding=4,
        border_radius=8,
        bgcolor=ft.Colors.with_opacity(0.60, ft.Colors.BLACK),
        content=ft.Row(
            [
                ft.Button("Imágenes", bgcolor=ft.Colors.with_opacity(0.90, ft.Colors.BLUE_800), color=ft.Colors.WHITE, on_click=lambda _e: abrir_selector_imagenes()),
                ft.Button("Audios", bgcolor=ft.Colors.with_opacity(0.90, ft.Colors.GREEN_800), color=ft.Colors.WHITE, on_click=lambda _e: abrir_selector_audios()),
                ft.Button("Ajustes", bgcolor=ft.Colors.with_opacity(0.90, ft.Colors.BLACK), color=ft.Colors.WHITE, on_click=lambda _e: abrir_menu_ajustes()),
                lbl_estado,
            ],
            spacing=4,
            wrap=True,
        ),
    )

    def mostrar_dialogo_permisos_al_iniciar():
        if verificar_acceso_almacenamiento():
            return

        def _abrir_ajustes(_ev):
            abierto = abrir_ajustes_permisos_android()
            if not abierto:
                lbl_gen_estado.value = "Ve a Ajustes del teléfono > Aplicaciones > permisos y activa Acceso a todos los archivos."
                safe_update()

        def _reintentar(_ev):
            dlg.open = False
            refrescar_nombres()
            refrescar_carpetas_ocr()
            if verificar_acceso_almacenamiento():
                lbl_gen_estado.value = "Acceso a archivos detectado."
            else:
                lbl_gen_estado.value = "Activa 'Acceso a todos los archivos' en Ajustes para ver imágenes y audios."
            safe_update()

        dlg = ft.AlertDialog(
            title=ft.Text("Acceso a todos los archivos"),
            content=ft.Text(
                "Para leer carpetas de imágenes, guiones y audios en tu memoria interna, activa 'Acceso a todos los archivos' para esta aplicación."
            ),
            actions=[
                ft.TextButton("Abrir Ajustes", on_click=_abrir_ajustes),
                ft.FilledButton("Ya lo activé", on_click=_reintentar),
            ],
        )
        page.overlay.append(dlg)
        dlg.open = True
        safe_update()

    def refrescar_nombres(seleccionar=None):
        nombres = listar_nombres_reutilizables()
        if not nombres:
            nombres = ["comic_cap_1"]
        spinner_nombres.options = [ft.dropdown.Option(n) for n in nombres]
        if seleccionar and seleccionar in nombres:
            spinner_nombres.value = seleccionar
        elif spinner_nombres.value not in nombres:
            spinner_nombres.value = nombres[0]

    def cargar_dialogos_si_existen(nombre_proyecto):
        nom = sanear_nombre(nombre_proyecto)
        ruta_vin = os.path.join(CARPETA_SALIDA_GUI, SUB_VINETAS, f"{nom}.txt")
        ruta_dia = os.path.join(CARPETA_SALIDA_GUI, SUB_DIALOGOS, f"{nom}.txt")
        if os.path.isfile(ruta_dia):
            try:
                _t, p_stem, p_num = leer_tareas_desde_archivos_guardados(ruta_vin, ruta_dia, "")
                state["textos_por_stem"].update(p_stem)
                state["textos_por_num"].update(p_num)
            except Exception:
                pass

    def cargar_archivo_en_editor(ruta_archivo):
        if not ruta_archivo or not os.path.exists(ruta_archivo):
            lbl_gen_estado.value = "No se pudo abrir el archivo .txt"
            safe_update()
            return
        try:
            contenido = normalizar_texto_guion(leer_texto_seguro(ruta_archivo))
            txt_guion.value = contenido
            vinetas, _b, _v, _p = separar_guion_en_dos_listas(contenido)
            state["lista_etiquetas_guion"] = vinetas
            base_sin_ext = os.path.splitext(os.path.basename(ruta_archivo))[0]
            if base_sin_ext and base_sin_ext.lower() != "guion":
                txt_carpeta.value = sanear_nombre(base_sin_ext)
            refrescar_nombres(seleccionar=base_sin_ext)
            lbl_gen_estado.value = f"Cargado: {os.path.basename(ruta_archivo)} ({len(vinetas)} viñetas)"
        except Exception as e:
            lbl_gen_estado.value = f"Error leyendo: {e}"
        safe_update()

    def abrir_dialogo_nombre_proyecto(_e=None):
        campo = ft.TextField(value=txt_carpeta.value or "comic_cap_1", label="Nombre del Anime / Capítulo")

        def _cerrar(dlg):
            dlg.open = False
            safe_update()

        def _guardar_solo(_e):
            nom = sanear_nombre(campo.value)
            txt_carpeta.value = nom
            refrescar_nombres(seleccionar=nom)
            lbl_gen_estado.value = f"Proyecto listo: {nom}"
            _cerrar(dlg)

        def _guardar_y_generar(_e):
            nom = sanear_nombre(campo.value)
            txt_carpeta.value = nom
            refrescar_nombres(seleccionar=nom)
            _cerrar(dlg)
            iniciar_flujo_completo(None)

        dlg = ft.AlertDialog(
            title=ft.Text("Identificar Proyecto"),
            content=campo,
            actions=[
                ft.TextButton("Guardar Nombre", on_click=_guardar_solo),
                ft.FilledButton("Separar y Generar", on_click=_guardar_y_generar),
            ],
        )
        page.overlay.append(dlg)
        dlg.open = True
        safe_update()

    def abrir_explorador_guiones(_e=None):
        try:
            os.makedirs(CARPETA_GUIONES, exist_ok=True)
        except Exception:
            pass
        if not os.path.isdir(state["ruta_explorador"]):
            state["ruta_explorador"] = CARPETA_GUIONES if os.path.isdir(CARPETA_GUIONES) else MEMORIA_INTERNA

        lista_col = ft.Column(scroll=ft.ScrollMode.AUTO, height=340, spacing=4)
        lbl_r = ft.Text(state["ruta_explorador"], size=11)

        def poblar():
            lista_col.controls.clear()
            lbl_r.value = state["ruta_explorador"]
            subs, txts = listar_contenido_carpeta(state["ruta_explorador"])
            for sub in subs:
                ruta_sub = os.path.join(state["ruta_explorador"], sub)

                def _entrar(_ev, d=ruta_sub):
                    state["ruta_explorador"] = d
                    poblar()
                    safe_update()

                lista_col.controls.append(ft.Button(f"[Carpeta] {sub}", on_click=_entrar))
            for r_txt in txts:

                def _elegir(_ev, a=r_txt):
                    dlg.open = False
                    safe_update()
                    cargar_archivo_en_editor(a)

                lista_col.controls.append(ft.Button(f"[TXT] {os.path.basename(r_txt)}", on_click=_elegir))
            if not subs and not txts:
                lista_col.controls.append(ft.Text("Sin carpetas ni .txt aquí.", size=12))

        def _atras(_ev):
            actual = os.path.abspath(state["ruta_explorador"])
            if actual not in (os.path.abspath(MEMORIA_INTERNA), "/"):
                padre = os.path.dirname(actual)
                if os.path.isdir(padre):
                    state["ruta_explorador"] = padre
                    poblar()
                    safe_update()

        def _ir_guiones(_ev):
            state["ruta_explorador"] = CARPETA_GUIONES
            poblar()
            safe_update()

        def _ir_mangas(_ev):
            state["ruta_explorador"] = RUTA_MANGAS if os.path.isdir(RUTA_MANGAS) else MEMORIA_INTERNA
            poblar()
            safe_update()

        poblar()
        dlg = ft.AlertDialog(
            title=ft.Text("Explorar Guiones .txt"),
            content=ft.Column(
                tight=True,
                spacing=6,
                controls=[
                    lbl_r,
                    ft.Row([
                        ft.Button("< Atrás", on_click=_atras),
                        ft.Button("Guiones", on_click=_ir_guiones),
                        ft.Button("Mangas", on_click=_ir_mangas),
                    ], spacing=4, wrap=True),
                    lista_col,
                ],
            ),
            actions=[
                ft.TextButton("Cerrar", on_click=lambda _ev: (setattr(dlg, "open", False), safe_update())),
            ],
        )
        page.overlay.append(dlg)
        dlg.open = True
        safe_update()

    def pegar_portapapeles(_e=None):
        def _aplicar_texto(texto_str):
            if texto_str and str(texto_str).strip():
                limpio = normalizar_texto_guion(str(texto_str))
                txt_guion.value = limpio
                vinetas, _b, _v, _p = separar_guion_en_dos_listas(limpio)
                state["lista_etiquetas_guion"] = vinetas
                try:
                    ruta_g = guardar_guion_txt(limpio, txt_carpeta.value)
                    lbl_gen_estado.value = f"Pegado ({len(vinetas)} bloques) -> {os.path.basename(ruta_g)}"
                except Exception:
                    lbl_gen_estado.value = f"Pegado ({len(vinetas)} bloques)"
                safe_update()
                return True
            return False

        async def _leer_clipboard_async():
            if hasattr(ft, "Clipboard"):
                try:
                    cb = ft.Clipboard()
                    if hasattr(cb, "get"):
                        val = cb.get()
                        if inspect.iscoroutine(val):
                            val = await val
                        if _aplicar_texto(val):
                            return
                except Exception:
                    pass
            if hasattr(page, "get_clipboard"):
                try:
                    val = page.get_clipboard()
                    if inspect.iscoroutine(val):
                        val = await val
                    if _aplicar_texto(val):
                        return
                except Exception:
                    pass
            lbl_gen_estado.value = "Portapapeles vacío o no disponible en este dispositivo."
            safe_update()

        if hasattr(page, "run_task"):
            page.run_task(_leer_clipboard_async)
        else:
            lbl_gen_estado.value = "Mantén presionado el cuadro y toca Pegar."
            safe_update()

    def aplicar_tartamudeo(_e=None):
        actual = txt_guion.value or ""
        if not actual.strip():
            lbl_gen_estado.value = "Pega o carga un guion primero"
        else:
            txt_guion.value = convertir_tartamudeo_en_texto(actual)
            lbl_gen_estado.value = "Tartamudeo convertido"
        safe_update()

    def solo_separar(_e=None):
        texto = normalizar_texto_guion(txt_guion.value or "")
        if not texto:
            lbl_gen_estado.value = "Pega o carga un guion antes de separar"
            safe_update()
            return
        nombre_proy = sanear_nombre(txt_carpeta.value)
        txt_carpeta.value = nombre_proy
        try:
            guardar_guion_txt(texto, nombre_proy)
            _rv, _rd, vinetas, bloques, vacios = ejecutar_separador_archivos(texto, nombre_proy)
        except PermissionError:
            lbl_gen_estado.value = "Sin permiso de archivos. Activa 'Acceso a todos los archivos' en Ajustes."
            safe_update()
            return
        if not vinetas:
            lbl_gen_estado.value = "No se detectaron líneas 'Imagen N' para separar"
            safe_update()
            return
        refrescar_nombres(seleccionar=nombre_proy)
        aviso = f" ({len(vacios)} sin texto)" if vacios else ""
        lbl_gen_estado.value = f"Guardados [{nombre_proy}]: {len(vinetas)} bloques / {len(bloques)} diálogos{aviso}"
        safe_update()

    def solo_renombrar(_e=None):
        nombre_proy = sanear_nombre(txt_carpeta.value)
        carpeta_out = os.path.join(CARPETA_AUDIOS_BASE, nombre_proy)
        ruta_vin = os.path.join(CARPETA_SALIDA_GUI, SUB_VINETAS, f"{nombre_proy}.txt")
        _ok, _tot, msg = renombrar_audios_con_txt_vinetas(carpeta_out, ruta_vin)
        lbl_gen_estado.value = msg
        safe_update()

    def limpiar_guion(_e=None):
        txt_guion.value = ""
        state["lista_etiquetas_guion"] = []
        lbl_gen_estado.value = "Cuadro de guion limpiado"
        safe_update()

    def iniciar_flujo_completo(_e=None):
        if state["generando"]:
            return
        if not HAS_EDGE_TTS:
            lbl_gen_estado.value = "Falta edge-tts en este entorno"
            safe_update()
            return

        nombre_sub = sanear_nombre(txt_carpeta.value)
        txt_carpeta.value = nombre_sub
        ruta_vinetas = os.path.join(CARPETA_SALIDA_GUI, SUB_VINETAS, f"{nombre_sub}.txt")
        ruta_dialogos = os.path.join(CARPETA_SALIDA_GUI, SUB_DIALOGOS, f"{nombre_sub}.txt")
        texto_bruto = normalizar_texto_guion(txt_guion.value or "")

        try:
            if texto_bruto:
                guardar_guion_txt(texto_bruto, nombre_sub)
                ruta_vinetas, ruta_dialogos, vinetas_sep, _b, _v = ejecutar_separador_archivos(
                    texto_bruto, nombre_sub
                )
                if not vinetas_sep:
                    lbl_gen_estado.value = "No se detectaron líneas 'Imagen N' para separar."
                    safe_update()
                    return
        except PermissionError:
            lbl_gen_estado.value = "Sin permiso de archivos. Activa 'Acceso a todos los archivos' en Ajustes."
            safe_update()
            return

        if not os.path.isfile(ruta_dialogos):
            lbl_gen_estado.value = f"No existe Dialogos/{nombre_sub}.txt. Escribe o separa un guion primero."
            safe_update()
            return

        carpeta_out = os.path.join(CARPETA_AUDIOS_BASE, nombre_sub)
        os.makedirs(carpeta_out, exist_ok=True)
        for viejo in os.listdir(carpeta_out):
            if viejo.lower().endswith(".mp3"):
                try:
                    os.remove(os.path.join(carpeta_out, viejo))
                except OSError:
                    pass

        tareas, p_stem, p_num = leer_tareas_desde_archivos_guardados(ruta_vinetas, ruta_dialogos, carpeta_out)
        state["textos_por_stem"] = p_stem
        state["textos_por_num"] = p_num
        if not tareas:
            lbl_gen_estado.value = f"El archivo Dialogos/{nombre_sub}.txt no tiene textos válidos."
            safe_update()
            return

        voz = spinner_voz.value or VOCES_DISPONIBLES[0]
        total = len(tareas)
        state["generando"] = True
        btn_generar.disabled = True
        barra_progreso.value = 0.0
        lbl_gen_estado.value = f"Generando {total} audios MP3 ({voz})..."
        safe_update()

        def _worker():
            def _on_prog(paso, tot, ok_c, err_c):
                def _u():
                    barra_progreso.value = paso / max(1, tot)
                    lbl_gen_estado.value = f"Generando {paso}/{tot} • OK:{ok_c} • Err:{err_c}"

                ui_call(_u)

            ok_c, err_c = asyncio.run(_generar_lote_mp3_concurrente(tareas, voz, _on_prog, concurrencia=3))
            msg_ren = ""
            if os.path.isfile(ruta_vinetas):
                _ro, _rt, msg_ren = renombrar_audios_con_txt_vinetas(carpeta_out, ruta_vinetas)

            def _fin():
                state["generando"] = False
                btn_generar.disabled = False
                refrescar_nombres(seleccionar=nombre_sub)
                lbl_gen_estado.value = f"Listo [{nombre_sub}]: {ok_c}/{total} MP3" + (
                    f" • {msg_ren}" if msg_ren else ""
                )
                if state["imagenes"]:
                    coinc = buscar_carpeta_audio_coincidente(os.path.dirname(state["imagenes"][0]))
                    if coinc and os.path.abspath(coinc) == os.path.abspath(carpeta_out):
                        cargar_carpeta_audios(carpeta_out, notificar=True)

            ui_call(_fin)

        threading.Thread(target=_worker, daemon=True).start()

    # ---------- AUDIO + SCROLL FLUIDO + MODO AUTOMÁTICO ----------
    def detener_automatizacion(reset_btn=True):
        state["auto_modo"] = False
        state["stop_loop"].set()
        if reset_btn:
            _set_btn_text(btn_auto, "Auto: OFF")

    async def _deslizar_nativo_async(destino_px, velocidad_px_seg, ev):
        """Desplazamiento continuo con scroll_to lineal para reducir vibración."""
        inicio_px = float(state["offset_actual_px"])
        objetivo_px = _limitar_offset(destino_px)
        distancia = abs(objetivo_px - inicio_px)
        if distancia < 2.0:
            state["offset_actual_px"] = objetivo_px
            return

        vel = max(20.0, float(velocidad_px_seg))
        duracion_seg = max(0.08, distancia / vel)
        duracion_ms = int(round(duracion_seg * 1000))
        curva = _curva_lineal()

        try:
            if hasattr(columna_vinetas, "scroll_to"):
                if curva is not None:
                    res = columna_vinetas.scroll_to(offset=objetivo_px, duration=duracion_ms, curve=curva)
                else:
                    res = columna_vinetas.scroll_to(offset=objetivo_px, duration=duracion_ms)
                if inspect.iscoroutine(res):
                    await res
        except Exception:
            pass

        t_ini = time.monotonic()
        while not ev.is_set():
            while state["pausado_manual"] and not ev.is_set():
                t_ini += 0.05
                await asyncio.sleep(0.05)
            if ev.is_set():
                break
            transcurrido = time.monotonic() - t_ini
            if transcurrido >= duracion_seg:
                state["offset_actual_px"] = objetivo_px
                break
            progreso = transcurrido / duracion_seg
            state["offset_actual_px"] = inicio_px + (objetivo_px - inicio_px) * progreso
            await asyncio.sleep(0.04)

    async def _esperar_async(segundos, ev):
        restante = max(0.0, float(segundos))
        while restante > 0.0 and not ev.is_set():
            while state["pausado_manual"] and not ev.is_set():
                await asyncio.sleep(0.06)
            if ev.is_set():
                break
            dt = min(0.05, restante)
            await asyncio.sleep(dt)
            restante -= dt

    def preparar_vineta_y_audio(idx, reproducir_sonido=True):
        total = len(state["imagenes"])
        if total == 0:
            return [], 0.0
        idx = max(0, min(total - 1, idx))
        state["indice_actual"] = idx
        recalcular_alturas_y_posiciones()
        top_px = state["posiciones_y_top"][idx] if idx < len(state["posiciones_y_top"]) else 0.0
        _fijar_scroll_directo(top_px)

        rutas_aud = resolver_audios_vineta(idx)
        dur_dialogo = duracion_para_audios(rutas_aud, idx)
        dur_total = dur_dialogo + (state["segundos_post_audio"] if rutas_aud else 0.0)

        lbl_estado.value = f"{idx + 1}/{total}"
        if rutas_aud:
            n_aud = len(rutas_aud)
            lbl_info_vineta.value = f"V.{idx + 1}/{total} • {n_aud} audio(s) (~{dur_total:.1f}s)"
            if reproducir_sonido:
                detener_audio()
                reproducir_audio_archivo(rutas_aud[0])
        else:
            lbl_info_vineta.value = f"V.{idx + 1}/{total} • Sin audio (~{dur_total:.1f}s)"
            if reproducir_sonido:
                detener_audio()

        return rutas_aud, dur_total

    def ir_a_vineta_manual(idx):
        total = len(state["imagenes"])
        if total == 0:
            return
        idx = max(0, min(total - 1, idx))
        if state["auto_modo"]:
            ciclo_automatico(idx)
        else:
            preparar_vineta_y_audio(idx, reproducir_sonido=True)
            safe_update()

    def _secuencia_movimientos_larga():
        base_pasos = list(state["pasos_larga"] or ["abajo"])
        if not base_pasos or base_pasos[0] != "abajo":
            secuencia_una_vez = ["abajo"] + base_pasos
        else:
            secuencia_una_vez = base_pasos
        reps = max(1, int(state["repeticiones_larga"] or 1))
        return secuencia_una_vez * reps

    def ciclo_automatico(inicio_idx):
        detener_automatizacion(reset_btn=False)
        ev = threading.Event()
        state["stop_loop"] = ev
        state["activo_id"] += 1
        my_id = state["activo_id"]
        state["auto_modo"] = True
        state["pausado_manual"] = False

        recalcular_alturas_y_posiciones()
        idx_arranque = max(0, min(len(state["imagenes"]) - 1, int(inicio_idx)))
        state["indice_actual"] = idx_arranque

        _set_btn_text(btn_auto, "Auto: ON")
        _set_btn_text(btn_pausar, "Pausar")
        safe_update()

        async def _runner_async():
            total = len(state["imagenes"])
            try:
                for idx in range(idx_arranque, total):
                    if ev.is_set() or state["activo_id"] != my_id:
                        break

                    recalcular_alturas_y_posiciones()
                    top_img = _limitar_offset(
                        state["posiciones_y_top"][idx] if idx < len(state["posiciones_y_top"]) else 0.0
                    )
                    state["indice_actual"] = idx
                    state["offset_actual_px"] = top_img

                    rutas_aud = resolver_audios_vineta(idx)
                    dur_total = duracion_para_audios(rutas_aud, idx) + (
                        state["segundos_post_audio"] if rutas_aud else 0.0
                    )
                    lbl_estado.value = f"{idx + 1}/{total}"
                    if rutas_aud:
                        lbl_info_vineta.value = (
                            f"V.{idx + 1}/{total} • {len(rutas_aud)} audio(s) (~{dur_total:.1f}s)"
                        )
                    else:
                        lbl_info_vineta.value = f"V.{idx + 1}/{total} • Sin audio (~{dur_total:.1f}s)"

                    try:
                        if hasattr(columna_vinetas, "scroll_to"):
                            res = columna_vinetas.scroll_to(offset=top_img, duration=0)
                            if inspect.iscoroutine(res):
                                await res
                    except Exception:
                        pass
                    safe_update()

                    if rutas_aud:
                        for i_aud, r_mp3 in enumerate(rutas_aud):
                            if ev.is_set() or state["activo_id"] != my_id:
                                break
                            detener_audio()
                            reproducir_audio_archivo(r_mp3)
                            dur_uno = duracion_mp3_segundos(r_mp3)
                            if i_aud + 1 < len(rutas_aud):
                                dur_uno += 0.45
                            await _esperar_async(dur_uno, ev)

                    alto_img = state["alturas_imgs"][idx] if idx < len(state["alturas_imgs"]) else alto_util_pantalla()
                    alto_vis = alto_util_pantalla()
                    exceso_px = max(0.0, alto_img - alto_vis)

                    if exceso_px > 20.0:
                        await _esperar_async(state["segundos_quieta_arriba"], ev)
                        if ev.is_set() or state["activo_id"] != my_id:
                            break
                        pasos = _secuencia_movimientos_larga()
                        for p in pasos:
                            if ev.is_set() or state["activo_id"] != my_id:
                                break
                            vel_larga_px = max(25.0, state["vel_comic_px"] * state["factor_larga"])
                            if p == "abajo":
                                await _deslizar_nativo_async(top_img + exceso_px, vel_larga_px, ev)
                                await _esperar_async(state["segundos_quieta_abajo"], ev)
                            elif p == "centro":
                                await _deslizar_nativo_async(top_img + (exceso_px * 0.5), vel_larga_px, ev)
                                await _esperar_async(state["segundos_quieta_centro"], ev)
                            else:
                                await _deslizar_nativo_async(top_img, vel_larga_px, ev)
                                await _esperar_async(state["segundos_quieta_arriba"], ev)

                        if state["segundos_post_audio"] > 0.0 and not ev.is_set():
                            await _esperar_async(state["segundos_post_audio"], ev)
                    else:
                        if not rutas_aud:
                            await _esperar_async(state["segundos_sin_audio"], ev)
                        elif state["segundos_post_audio"] > 0.0:
                            await _esperar_async(state["segundos_post_audio"], ev)

                    if ev.is_set() or state["activo_id"] != my_id:
                        break

                    if idx + 1 < total:
                        sig_idx = idx + 1
                        sig_top = _limitar_offset(
                            state["posiciones_y_top"][sig_idx]
                            if sig_idx < len(state["posiciones_y_top"])
                            else top_img + alto_img
                        )
                        await _deslizar_nativo_async(sig_top, state["vel_comic_px"], ev)
                        state["indice_actual"] = sig_idx
                        lbl_estado.value = f"{sig_idx + 1}/{total}"
                        safe_update()
            finally:
                if state["activo_id"] == my_id:
                    state["auto_modo"] = False
                    _set_btn_text(btn_auto, "Auto: OFF")
                    if not ev.is_set():
                        lbl_info_vineta.value = f"Completado ({total}/{total} imágenes)"
                    safe_update()

        run_coro_seguro(_runner_async())

    def toggle_auto(_e=None):
        if not state["imagenes"]:
            lbl_info_vineta.value = "Primero carga una carpeta de imágenes"
            safe_update()
            return
        if state["auto_modo"]:
            detener_automatizacion(reset_btn=True)
            lbl_info_vineta.value = "Automático detenido"
            safe_update()
        else:
            recalcular_alturas_y_posiciones()
            idx_visible = detectar_indice_visible()
            state["indice_actual"] = idx_visible
            top_visible = _limitar_offset(
                state["posiciones_y_top"][idx_visible] if idx_visible < len(state["posiciones_y_top"]) else 0.0
            )
            state["offset_actual_px"] = top_visible
            ciclo_automatico(idx_visible)

    def toggle_pausa(_e=None):
        state["pausado_manual"] = not state["pausado_manual"]
        _set_btn_text(btn_pausar, "Reanudar" if state["pausado_manual"] else "Pausar")
        pausar_o_reanudar_audio(state["pausado_manual"])
        lbl_info_vineta.value = "Pausado" if state["pausado_manual"] else "Reanudado"
        safe_update()

    def toggle_silenciar(_e=None):
        state["silenciado"] = not state["silenciado"]
        _set_btn_text(btn_silenciar, "Con sonido" if state["silenciado"] else "Silenciar")
        if audio_player is not None:
            try:
                audio_player.volume = 0.0 if state["silenciado"] else 1.0
            except Exception:
                pass
        lbl_info_vineta.value = "Silenciado" if state["silenciado"] else "Sonido activado"
        safe_update()

    def repetir_audio(_e=None):
        if not state["imagenes"]:
            return
        recalcular_alturas_y_posiciones()
        idx = detectar_indice_visible()
        state["indice_actual"] = idx
        if state["auto_modo"]:
            ciclo_automatico(idx)
        else:
            preparar_vineta_y_audio(idx, reproducir_sonido=True)
            safe_update()

    def aplicar_visibilidad_overlay():
        vis = state["botones_visibles"]
        pc = state["pantalla_completa"]
        barra_flotante_superior.visible = vis
        panel_controles_inferior.visible = vis
        btn_prev_flotante.visible = vis
        btn_next_flotante.visible = vis
        btn_ver_flotante.visible = not vis
        btn_salir_pc_flotante.visible = (not vis) and pc
        barra_tabs_externa.visible = not pc

    def alternar_pantalla_completa(_e=None):
        state["pantalla_completa"] = not state["pantalla_completa"]
        _set_btn_text(btn_pc, "Salir P.C." if state["pantalla_completa"] else "P.C.")
        try:
            if hasattr(page, "window") and page.window is not None:
                page.window.full_screen = state["pantalla_completa"]
        except Exception:
            pass
        aplicar_visibilidad_overlay()
        recalcular_alturas_y_posiciones()
        safe_update()

    def alternar_ocultar(_e=None):
        state["botones_visibles"] = not state["botones_visibles"]
        aplicar_visibilidad_overlay()
        safe_update()

    def cargar_carpeta_imagenes(carpeta):
        detener_automatizacion(reset_btn=True)
        detener_audio()
        imgs = listar_imagenes(carpeta)
        state["imagenes"] = imgs
        state["dimensiones_orig"] = [leer_dimensiones_rapidas(r) for r in imgs]
        state["indice_actual"] = 0
        state["offset_actual_px"] = 0.0
        columna_vinetas.controls.clear()

        if not imgs:
            lbl_estado.value = "0 imgs"
            lbl_info_vineta.value = f"Sin imágenes en {carpeta}"
            safe_update()
            return

        recalcular_alturas_y_posiciones()
        for idx, ruta in enumerate(imgs):
            columna_vinetas.controls.append(
                ft.Image(
                    key=f"img_{idx}",
                    src=ruta,
                    fit=ft.BoxFit.FIT_WIDTH,
                )
            )

        lbl_estado.value = f"1/{len(imgs)}"
        lbl_info_vineta.value = f"Cargadas {len(imgs)} imágenes ({os.path.basename(os.path.normpath(carpeta))})"

        nombre_carp = os.path.basename(os.path.normpath(carpeta))
        cargar_dialogos_si_existen(nombre_carp)
        aud_coincidente = buscar_carpeta_audio_coincidente(carpeta)
        if aud_coincidente:
            cargar_carpeta_audios(aud_coincidente, notificar=True)
        else:
            safe_update()

    def cargar_carpeta_audios(carpeta_aud, notificar=False):
        state["carpeta_audio_actual"] = carpeta_aud
        state["audios_por_stem"], state["audios_por_num"] = cargar_mapa_audios_por_nombre(carpeta_aud)
        nombre_proy = os.path.basename(os.path.normpath(carpeta_aud))
        cargar_dialogos_si_existen(nombre_proy)
        total_aud = sum(len(v) for v in state["audios_por_num"].values()) or len(state["audios_por_stem"])
        if notificar:
            lbl_info_vineta.value = f"{len(state['imagenes'])} imgs • {total_aud} aud ({nombre_proy})"
        safe_update()

    def abrir_selector_imagenes(_e=None):
        try:
            subs = listar_subcarpetas_mangas(state["ruta_base"])
        except PermissionError:
            lbl_info_vineta.value = "Sin permiso de lectura. Activa 'Acceso a todos los archivos' en Ajustes."
            safe_update()
            return

        opciones = subs if subs else ["(Esta carpeta)"]
        dd = ft.Dropdown(value=opciones[0], options=[ft.dropdown.Option(o) for o in opciones])

        def _ok(_ev):
            elegida = dd.value
            carp = os.path.join(state["ruta_base"], elegida) if elegida != "(Esta carpeta)" else state["ruta_base"]
            dlg.open = False
            safe_update()
            cargar_carpeta_imagenes(carp)

        dlg = ft.AlertDialog(
            title=ft.Text("Carpeta de imágenes"),
            content=ft.Column(tight=True, controls=[ft.Text(state["ruta_base"], size=11), dd]),
            actions=[
                ft.TextButton("Cancelar", on_click=lambda _ev: (setattr(dlg, "open", False), safe_update())),
                ft.FilledButton("Cargar", on_click=_ok),
            ],
        )
        page.overlay.append(dlg)
        dlg.open = True
        safe_update()

    def abrir_selector_audios(_e=None):
        carpetas = listar_carpetas_de_audios()
        opciones = carpetas if carpetas else ["(Sin carpetas de audio)"]
        dd = ft.Dropdown(value=opciones[0], options=[ft.dropdown.Option(o) for o in opciones])

        def _ok(_ev):
            elegida = dd.value
            dlg.open = False
            safe_update()
            if elegida and not elegida.startswith("(Sin carpetas"):
                cargar_carpeta_audios(os.path.join(CARPETA_AUDIOS_BASE, elegida), notificar=True)

        dlg = ft.AlertDialog(
            title=ft.Text("Carpeta de audios"),
            content=ft.Column(tight=True, controls=[ft.Text(CARPETA_AUDIOS_BASE, size=11), dd]),
            actions=[
                ft.TextButton("Cancelar", on_click=lambda _ev: (setattr(dlg, "open", False), safe_update())),
                ft.FilledButton("Vincular", on_click=_ok),
            ],
        )
        page.overlay.append(dlg)
        dlg.open = True
        safe_update()

    def abrir_ajustes_comic(_e=None):
        dd_vel = ft.Dropdown(
            label="Deslizar cómic completo",
            value=next((k for k, v in VEL_COMIC_PX_SEG.items() if v == state["vel_comic_px"]), "Leve"),
            options=[ft.dropdown.Option(o) for o in OPCIONES_VEL_COMIC],
        )
        dd_post = ft.Dropdown(
            label="Tras Audio (espera)",
            value=f"{state['segundos_post_audio']}s",
            options=[ft.dropdown.Option(o) for o in ESPERAS_POST_AUDIO],
        )
        dd_sin = ft.Dropdown(
            label="Sin Audio (pausa)",
            value=f"{state['segundos_sin_audio']}s",
            options=[ft.dropdown.Option(o) for o in PAUSAS_SIN_AUDIO],
        )
        dd_enlace = ft.Dropdown(
            label="Vínculo de audio",
            value="Exacto" if state["modo_estricto_nombre"] else "Nº",
            options=[ft.dropdown.Option("Nº"), ft.dropdown.Option("Exacto")],
        )

        def _guardar(_ev):
            state["vel_comic_px"] = VEL_COMIC_PX_SEG.get(dd_vel.value, 115.0)
            state["segundos_post_audio"] = float((dd_post.value or "1.5s").replace("s", ""))
            state["segundos_sin_audio"] = float((dd_sin.value or "3.5s").replace("s", ""))
            state["modo_estricto_nombre"] = dd_enlace.value == "Exacto"
            dlg.open = False
            if state["auto_modo"] and state["imagenes"]:
                ciclo_automatico(state["indice_actual"])
            else:
                lbl_info_vineta.value = f"Velocidad aplicada: {dd_vel.value}"
                safe_update()

        dlg = ft.AlertDialog(
            title=ft.Text("Ajustes todo el cómic"),
            content=ft.Column(tight=True, spacing=8, controls=[dd_vel, dd_post, dd_sin, dd_enlace]),
            actions=[ft.FilledButton("Listo", on_click=_guardar)],
        )
        page.overlay.append(dlg)
        dlg.open = True
        safe_update()

    def abrir_ajustes_largas(_e=None):
        dd_vel_l = ft.Dropdown(
            label="Deslizar imagen larga",
            value=next((k for k, v in FACTOR_LARGA.items() if v == state["factor_larga"]), "Leve"),
            options=[ft.dropdown.Option(o) for o in OPCIONES_VEL_LARGA],
        )
        dd_qa = ft.Dropdown(
            label="Quieta arriba",
            value=f"{state['segundos_quieta_arriba']}s",
            options=[ft.dropdown.Option(o) for o in TIEMPOS_QUIETA],
        )
        dd_qc = ft.Dropdown(
            label="Quieta centro",
            value=f"{state['segundos_quieta_centro']}s",
            options=[ft.dropdown.Option(o) for o in TIEMPOS_QUIETA],
        )
        dd_qb = ft.Dropdown(
            label="Quieta abajo",
            value=f"{state['segundos_quieta_abajo']}s",
            options=[ft.dropdown.Option(o) for o in TIEMPOS_QUIETA],
        )
        dd_rep = ft.Dropdown(
            label="Repeticiones",
            value=f"{state['repeticiones_larga']}x",
            options=[ft.dropdown.Option(o) for o in REPETICIONES_LARGA],
        )
        pasos_temp = list(state["pasos_larga"] or ["abajo"])
        lbl_pasos = ft.Text(" → ".join(ETIQUETA_PASO.get(p, p) for p in pasos_temp), size=12)

        def _add_p(p):
            if len(pasos_temp) >= 8:
                pasos_temp.pop(0)
            pasos_temp.append(p)
            lbl_pasos.value = " → ".join(ETIQUETA_PASO.get(x, x) for x in pasos_temp)
            safe_update()

        def _reset_p(_ev):
            pasos_temp.clear()
            pasos_temp.append("abajo")
            lbl_pasos.value = ETIQUETA_PASO["abajo"]
            safe_update()

        def _guardar(_ev):
            state["factor_larga"] = FACTOR_LARGA.get(dd_vel_l.value, 0.85)
            state["segundos_quieta_arriba"] = float((dd_qa.value or "1.0s").replace("s", ""))
            state["segundos_quieta_centro"] = float((dd_qc.value or "0.5s").replace("s", ""))
            state["segundos_quieta_abajo"] = float((dd_qb.value or "0.5s").replace("s", ""))
            state["repeticiones_larga"] = int((dd_rep.value or "1x").replace("x", ""))
            state["pasos_larga"] = list(pasos_temp) if pasos_temp else ["abajo"]
            dlg.open = False
            if state["auto_modo"] and state["imagenes"]:
                ciclo_automatico(state["indice_actual"])
            else:
                lbl_info_vineta.value = f"Ajustes largas aplicados ({dd_vel_l.value})"
                safe_update()

        dlg = ft.AlertDialog(
            title=ft.Text("Ajustes imágenes largas"),
            content=ft.Column(
                tight=True,
                spacing=6,
                controls=[
                    dd_vel_l,
                    dd_qa,
                    dd_qc,
                    dd_qb,
                    dd_rep,
                    ft.Text("Movimientos (predeterminado ↓ Abajo):", size=12),
                    ft.Row([
                        ft.Button("↓ Abajo", on_click=lambda _ev: _add_p("abajo")),
                        ft.Button("• Centro", on_click=lambda _ev: _add_p("centro")),
                        ft.Button("↑ Arriba", on_click=lambda _ev: _add_p("arriba")),
                        ft.Button("Borrar", on_click=_reset_p),
                    ], spacing=4, wrap=True),
                    lbl_pasos,
                ],
            ),
            actions=[ft.FilledButton("Listo", on_click=_guardar)],
        )
        page.overlay.append(dlg)
        dlg.open = True
        safe_update()

    def abrir_menu_ajustes(_e=None):
        dlg = ft.AlertDialog(
            title=ft.Text("Ajustes"),
            content=ft.Column(
                tight=True,
                spacing=8,
                controls=[
                    ft.Button("Ajustes todo el cómic", on_click=lambda _ev: (setattr(dlg, "open", False), safe_update(), abrir_ajustes_comic())),
                    ft.Button("Ajustes imágenes largas", on_click=lambda _ev: (setattr(dlg, "open", False), safe_update(), abrir_ajustes_largas())),
                ],
            ),
            actions=[ft.TextButton("Cerrar", on_click=lambda _ev: (setattr(dlg, "open", False), safe_update()))],
        )
        page.overlay.append(dlg)
        dlg.open = True
        safe_update()

    # ---------- CONSTRUCCIÓN DE VISTAS ----------
    vista_generador = ft.Column(
        scroll=ft.ScrollMode.AUTO,
        expand=True,
        spacing=6,
        controls=[
            ft.Row([
                ft.Text("Existentes:", size=12),
                spinner_nombres,
                ft.Button("Usar", on_click=lambda _ev: (
                    setattr(txt_carpeta, "value", sanear_nombre(spinner_nombres.value)),
                    setattr(lbl_gen_estado, "value", f"Proyecto activo: {txt_carpeta.value}"),
                    safe_update(),
                )),
            ], spacing=6),
            ft.Row([
                ft.Text("Proyecto:", size=12),
                txt_carpeta,
                ft.Button("Nombrar", on_click=abrir_dialogo_nombre_proyecto),
            ], spacing=6),
            ft.Row([
                ft.Text("Voz TTS:", size=12),
                spinner_voz,
            ], spacing=6),
            ft.Row([
                ft.Button("Pegar", on_click=pegar_portapapeles),
                ft.Button("Guión .txt", on_click=abrir_explorador_guiones),
                ft.Button("Separar", on_click=solo_separar),
                ft.Button("Renomb.", on_click=solo_renombrar),
                ft.Button("Tartam.", on_click=aplicar_tartamudeo),
                ft.Button("Limpiar", on_click=limpiar_guion),
            ], spacing=4, wrap=True),
            txt_guion,
            barra_progreso,
            lbl_gen_estado,
            btn_generar,
        ],
    )

    vista_ocr = ft.Column(
        scroll=ft.ScrollMode.AUTO,
        expand=True,
        spacing=6,
        controls=[
            lbl_ocr_carpeta,
            ft.Row([
                dd_ocr_carpeta,
                ft.Button("Actualizar", on_click=lambda _ev: (refrescar_carpetas_ocr(), safe_update())),
            ], spacing=6),
            ft.Row([
                dd_ocr_sentido,
                ft.Button("Ejecutar OCR", bgcolor=ft.Colors.BLUE_700, color=ft.Colors.WHITE, on_click=iniciar_ocr_carpeta),
            ], spacing=6),
            ft.Row([
                ft.Button("Pasar a Guion/Audios", bgcolor=ft.Colors.GREEN_700, color=ft.Colors.WHITE, on_click=pasar_ocr_a_guion_y_audios),
            ], spacing=4, wrap=True),
            txt_ocr_resultado,
            lbl_ocr_estado,
        ],
    )

    def _ir_a_tab(idx_tab):
        if idx_tab == 0:
            detener_automatizacion(reset_btn=True)
            detener_audio()
            if state["pantalla_completa"]:
                alternar_pantalla_completa()
            contenedor_tab.content = vista_generador
        elif idx_tab == 1:
            contenedor_tab.content = vista_lector
        else:
            detener_automatizacion(reset_btn=True)
            detener_audio()
            if state["pantalla_completa"]:
                alternar_pantalla_completa()
            refrescar_carpetas_ocr()
            contenedor_tab.content = vista_ocr
        safe_update()

    btn_generar.on_click = iniciar_flujo_completo
    btn_pausar.on_click = toggle_pausa
    btn_silenciar.on_click = toggle_silenciar
    btn_repetir.on_click = repetir_audio
    btn_auto.on_click = toggle_auto
    btn_pc.on_click = alternar_pantalla_completa
    btn_ocultar.on_click = alternar_ocultar
    btn_volver_guion.on_click = lambda _ev: _ir_a_tab(0)

    btn_prev_flotante.on_click = lambda _ev: ir_a_vineta_manual(detectar_indice_visible() - 1)
    btn_next_flotante.on_click = lambda _ev: ir_a_vineta_manual(detectar_indice_visible() + 1)
    btn_ver_flotante.on_click = alternar_ocultar
    btn_salir_pc_flotante.on_click = alternar_pantalla_completa

    vista_lector = ft.Stack(
        expand=True,
        controls=[
            columna_vinetas,
            barra_flotante_superior,
            btn_prev_flotante,
            btn_next_flotante,
            panel_controles_inferior,
            btn_ver_flotante,
            btn_salir_pc_flotante,
        ],
    )

    contenedor_tab = ft.Container(content=vista_generador, expand=True, padding=4)

    barra_tabs_externa = ft.Row(
        [
            ft.FilledButton("1. Guion/Audios", on_click=lambda _ev: _ir_a_tab(0), expand=True),
            ft.FilledButton("2. Lector", on_click=lambda _ev: _ir_a_tab(1), expand=True),
            ft.FilledButton("3. OCR", on_click=lambda _ev: _ir_a_tab(2), expand=True),
        ],
        spacing=4,
    )

    page.add(
        ft.SafeArea(
            expand=True,
            content=ft.Column(
                expand=True,
                spacing=4,
                controls=[barra_tabs_externa, contenedor_tab],
            ),
        )
    )

    refrescar_nombres()
    refrescar_carpetas_ocr()
    aplicar_visibilidad_overlay()
    safe_update()
    mostrar_dialogo_permisos_al_iniciar()


if __name__ == "__main__":
    if hasattr(ft, "run"):
        ft.run(main)
    else:
        ft.app(target=main)
