// Local preview server for the slides. No dependencies.
// Usage: npm start            (http://localhost:8000)
//        PORT=3000 npm start
//        HOST=0.0.0.0 npm start   (allow access from other machines)
import { createReadStream } from "node:fs";
import { stat } from "node:fs/promises";
import { createServer } from "node:http";
import { extname, join, normalize, sep } from "node:path";
import { fileURLToPath } from "node:url";

const root = fileURLToPath(new URL(".", import.meta.url));
const port = Number(process.env.PORT) || 8000;
const host = process.env.HOST || "127.0.0.1";

const types = {
	".html": "text/html; charset=utf-8",
	".css": "text/css; charset=utf-8",
	".js": "text/javascript; charset=utf-8",
	".mjs": "text/javascript; charset=utf-8",
	".json": "application/json; charset=utf-8",
	".svg": "image/svg+xml",
	".png": "image/png",
	".jpg": "image/jpeg",
	".jpeg": "image/jpeg",
	".gif": "image/gif",
	".webp": "image/webp",
	".ico": "image/x-icon",
	".woff": "font/woff",
	".woff2": "font/woff2",
	".ttf": "font/ttf",
	".pdf": "application/pdf",
};

createServer(async (req, res) => {
	let pathname;
	try {
		pathname = decodeURIComponent(new URL(req.url, "http://x").pathname);
	} catch {
		res.writeHead(400).end("Bad request");
		return;
	}
	let file = normalize(join(root, pathname));
	if (file !== root.replace(/[\\/]$/, "") && !file.startsWith(root.endsWith(sep) ? root : root + sep)) {
		res.writeHead(403).end("Forbidden");
		return;
	}
	try {
		let info = await stat(file);
		if (info.isDirectory()) {
			file = join(file, "index.html");
			info = await stat(file);
		}
		res.writeHead(200, {
			"Content-Type": types[extname(file).toLowerCase()] || "application/octet-stream",
			"Content-Length": info.size,
			"Cache-Control": "no-cache",
		});
		createReadStream(file).pipe(res);
	} catch {
		res.writeHead(404).end("Not found");
	}
}).listen(port, host, () => {
	console.log(`Slides: http://${host === "0.0.0.0" ? "localhost" : host}:${port}/`);
});
