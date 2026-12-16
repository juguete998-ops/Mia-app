import flet as ft

def main(page: ft.Page):
    text = ft.Text(value="Hola, Flet!")
    page.add(text)

ft.app(target=main)
