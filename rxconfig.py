import reflex as rx

config = rx.Config(
    app_name="team_dash",
    plugins=[
        rx.plugins.SitemapPlugin(),
        rx.plugins.TailwindV4Plugin(),
    ]
)