from workers import Response, WorkerEntrypoint

from render_page import render


class Default(WorkerEntrypoint):
    async def fetch(self, request):
        if request.method != "POST":
            return Response("Method not allowed", status=405)
        path = request.headers.get("X-NIRF-Path")
        return Response(render(path, await request.text()), headers={"Content-Type": "text/html; charset=utf-8"})
