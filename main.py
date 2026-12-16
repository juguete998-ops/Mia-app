import os
import re
import flet as ft

EXTENSIONES_IMG = (".png", ".jpg", ".jpeg", ".webp", ".bmp")
RUTA_MANGAS = "/storage/emulated/0/Download/Mangas"


def clave_natural(nombre):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", nombre or "")]


def listar_carpetas_mangas():
    if not os.path.exists(RUTA_MANGAS):
        return [], f"No existe la ruta: {RUTA_MANGAS}"
    if not os.path.isdir(RUTA_MANGAS):
        return [], f"La ruta no es carpeta: {RUTA_MANGAS}"

    try:
        items = os.listdir(RUTA_MANGAS)
    except PermissionError as e:
        return [], f"Sin permiso para leer Mangas: {e}"
    except OSError as e:
        return [], f"Error al leer Mangas: {e}"

    carpetas = []
    for item in items:
        ruta = os.path.join(RUTA_MANGAS, item)
        try:
            if os.path.isdir(ruta):
                carpetas.append(item)
        except OSError:
            continue

    carpetas.sort(key=clave_natural)
    return carpetas, None


def listar_imagenes_en_carpeta(ruta_carpeta):
    if not os.path.isdir(ruta_carpeta):
        return [], "La carpeta elegida no existe o no es accesible."

    archivos_directos = []
    try:
        items = os.listdir(ruta_carpeta)
    except PermissionError as e:
        return [], f"Permiso denegado al abrir la carpeta ({e})"
    except OSError as e:
        return [], f"Error leyendo carpeta ({e})"

    for item in items:
        ruta = os.path.join(ruta_carpeta, item)
        try:
            if os.path.isfile(ruta) and item.lower().endswith(EXTENSIONES_IMG):
                archivos_directos.append(ruta)
        except OSError:
            continue

    if archivos_directos:
        archivos_directos.sort(key=lambda r: clave_natural(os.path.basename(r)))
        return archivos_directos, None

    archivos_subcarpetas = []
    error_walk = None

    def _on_walk_error(err):
        nonlocal error_walk
        if error_walk is None:
            error_walk = str(err)

    try:
        for raiz, _dirs, archivos in os.walk(ruta_carpeta, onerror=_on_walk_error):
            for nombre in archivos:
                if nombre.lower().endswith(EXTENSIONES_IMG):
                    archivos_subcarpetas.append(os.path.join(raiz, nombre))
    except PermissionError as e:
        return [], f"Permiso denegado en subcarpetas ({e})"
    except OSError as e:
        return [], f"Error recorriendo subcarpetas ({e})"

    archivos_subcarpetas.sort(
        key=lambda r: (
            clave_natural(os.path.relpath(os.path.dirname(r), ruta_carpeta)),
            clave_natural(os.path.basename(r)),
        )
    )

    if not archivos_subcarpetas and error_walk:
        return [], f"0 imágenes • Aviso: {error_walk}"

    return archivos_subcarpetas, None


def main(page: ft.Page):
    page.title = "Lector de Cómics"
    page.bgcolor = ft.Colors.BLACK
    page.padding = 0

    perm_handler = ft.PermissionHandler()
    page.overlay.append(perm_handler)

    carpeta_seleccionada = {"nombre": None}

    lbl_estado = ft.Text(
        "Elige una carpeta de Mangas",
        color=ft.Colors.WHITE,
        size=13,
        selectable=True,
    )
    lista_imagenes = ft.Column(
        scroll=ft.ScrollMode.AUTO,
        expand=True,
        spacing=0,
    )
    fila_carpetas = ft.Row(scroll=ft.ScrollMode.AUTO, spacing=8)

    def cargar_carpeta(nombre_carpeta):
        carpeta_seleccionada["nombre"] = nombre_carpeta
        ruta_carpeta = os.path.join(RUTA_MANGAS, nombre_carpeta)
        imgs, err = listar_imagenes_en_carpeta(ruta_carpeta)
        lista_imagenes.controls.clear()

        if err:
            lbl_estado.value = f"{nombre_carpeta}: {err}"
            page.update()
            return

        if not imgs:
            lbl_estado.value = f"{nombre_carpeta}: 0 imágenes (revisa si hay .png/.jpg/.webp)"
            page.update()
            return

        for ruta_img in imgs:
            lista_imagenes.controls.append(
                ft.Image(
                    src=ruta_img,
                    fit=ft.BoxFit.FIT_WIDTH,
                )
            )

        lbl_estado.value = f"{nombre_carpeta}: {len(imgs)} imágenes"
        page.update()

    def refrescar_carpetas():
        fila_carpetas.controls.clear()
        carpetas, err_base = listar_carpetas_mangas()
        if err_base:
            lbl_estado.value = err_base
        elif not carpetas:
            lbl_estado.value = f"No se encontraron carpetas en {RUTA_MANGAS}"
        else:
            for nombre in carpetas:
                fila_carpetas.controls.append(
                    ft.Button(
                        content=ft.Text(nombre),
                        on_click=lambda e, nom=nombre: cargar_carpeta(nom),
                    )
                )
            if carpeta_seleccionada["nombre"] in carpetas:
                cargar_carpeta(carpeta_seleccionada["nombre"])
        page.update()

    async def solicitar_permisos_almacenamiento(_e=None):
        try:
            # Intenta solicitar permisos estándar primero
            for p_type in (
                ft.PermissionType.STORAGE,
                ft.PermissionType.PHOTOS,
            ):
                try:
                    await perm_handler.request_permission(p_type)
                except Exception:
                    pass

            # Verifica si ya tenemos acceso de todos los archivos
            estado_manage = None
            try:
                estado_manage = await perm_handler.check_permission(
                    ft.PermissionType.MANAGE_EXTERNAL_STORAGE
                )
            except Exception:
                pass

            if estado_manage != ft.PermissionStatus.GRANTED:
                lbl_estado.value = (
                    "Activa 'Permitir administrar todos los archivos' en Ajustes y vuelve aquí."
                )
                page.update()
                try:
                    await perm_handler.open_app_settings()
                except Exception:
                    pass
        except Exception as ex:
            lbl_estado.value = f"Error al pedir permisos: {ex}"

        refrescar_carpetas()

    btn_permisos = ft.Button(
        content=ft.Text("Permiso Almacenamiento"),
        on_click=solicitar_permisos_almacenamiento,
    )
    btn_recargar = ft.Button(
        content=ft.Text("Recargar"),
        on_click=lambda _e: refrescar_carpetas(),
    )

    refrescar_carpetas()

    contenido = ft.Container(
        expand=True,
        padding=8,
        content=ft.Column(
            expand=True,
            spacing=8,
            controls=[
                ft.Row(
                    scroll=ft.ScrollMode.AUTO,
                    spacing=8,
                    controls=[btn_permisos, btn_recargar],
                ),
                fila_carpetas,
                lbl_estado,
                lista_imagenes,
            ],
        ),
    )

    page.add(
        ft.SafeArea(
            expand=True,
            content=contenido,
        )
    )

    # Pedir permisos automáticamente al iniciar
    page.run_task(solicitar_permisos_almacenamiento)


ft.run(main)
