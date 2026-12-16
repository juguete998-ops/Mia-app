import os
import re
import flet as ft

EXTENSIONES_IMG = (".png", ".jpg", ".jpeg", ".webp", ".bmp")
RUTA_MANGAS = "/storage/emulated/0/Download/Mangas"


def clave_natural(nombre):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", nombre or "")]


def listar_carpetas_mangas():
    if not os.path.isdir(RUTA_MANGAS):
        return []
    carpetas = []
    for item in os.listdir(RUTA_MANGAS):
        ruta = os.path.join(RUTA_MANGAS, item)
        if os.path.isdir(ruta):
            carpetas.append(item)
    carpetas.sort(key=clave_natural)
    return carpetas


def listar_imagenes_en_carpeta(ruta_carpeta):
    if not os.path.isdir(ruta_carpeta):
        return []

    archivos_directos = []
    for item in os.listdir(ruta_carpeta):
        ruta = os.path.join(ruta_carpeta, item)
        if os.path.isfile(ruta) and item.lower().endswith(EXTENSIONES_IMG):
            archivos_directos.append(ruta)

    if archivos_directos:
        archivos_directos.sort(key=lambda r: clave_natural(os.path.basename(r)))
        return archivos_directos

    archivos_subcarpetas = []
    for raiz, _dirs, archivos in os.walk(ruta_carpeta):
        for nombre in archivos:
            if nombre.lower().endswith(EXTENSIONES_IMG):
                archivos_subcarpetas.append(os.path.join(raiz, nombre))

    archivos_subcarpetas.sort(
        key=lambda r: (
            clave_natural(os.path.relpath(os.path.dirname(r), ruta_carpeta)),
            clave_natural(os.path.basename(r)),
        )
    )
    return archivos_subcarpetas


def main(page: ft.Page):
    page.title = "Lector de Cómics"
    page.bgcolor = ft.Colors.BLACK
    page.padding = 0

    lbl_estado = ft.Text("Elige una carpeta de Mangas", color=ft.Colors.WHITE, size=14)
    lista_imagenes = ft.Column(
        scroll=ft.ScrollMode.AUTO,
        expand=True,
        spacing=0,
    )
    fila_carpetas = ft.Row(scroll=ft.ScrollMode.AUTO, spacing=8)

    def cargar_carpeta(nombre_carpeta):
        ruta_carpeta = os.path.join(RUTA_MANGAS, nombre_carpeta)
        imgs = listar_imagenes_en_carpeta(ruta_carpeta)
        lista_imagenes.controls.clear()

        if not imgs:
            lbl_estado.value = f"{nombre_carpeta}: 0 imágenes"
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

    carpetas = listar_carpetas_mangas()
    if not carpetas:
        lbl_estado.value = f"No se encontraron carpetas en {RUTA_MANGAS}"
    else:
        for nombre in carpetas:
            fila_carpetas.controls.append(
                ft.Button(
                    content=ft.Text(nombre),
                    on_click=lambda e, nom=nombre: cargar_carpeta(nom),
                )
            )

    contenido = ft.Container(
        expand=True,
        padding=8,
        content=ft.Column(
            expand=True,
            spacing=8,
            controls=[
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


ft.run(main)
