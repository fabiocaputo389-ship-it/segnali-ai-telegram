const http = require("http");
const fs = require("fs");
const path = require("path");

const PORT = process.env.PORT || 10000;
const HOST = "0.0.0.0";

const CANDIDATES = [
  path.join(__dirname, "index.html"),
  path.join(__dirname, "public", "index.html"),
  path.join(__dirname, "dist", "index.html")
];

function findIndexFile() {
  return CANDIDATES.find((p) => fs.existsSync(p));
}

const server = http.createServer((req, res) => {
  const urlPath = (req.url || "/").split("?")[0];

  if (urlPath === "/health") {
    res.writeHead(200, { "Content-Type": "application/json; charset=utf-8" });
    res.end(JSON.stringify({ status: "ok" }));
    return;
  }

  const indexPath = findIndexFile();
  if (!indexPath) {
    console.error("index.html non trovato. File in __dirname:", fs.readdirSync(__dirname));
    res.writeHead(500, { "Content-Type": "text/plain; charset=utf-8" });
    res.end("Errore nel caricamento di index.html");
    return;
  }

  fs.readFile(indexPath, (err, data) => {
    if (err) {
      console.error("Errore lettura index.html:", err.message);
      res.writeHead(500, { "Content-Type": "text/plain; charset=utf-8" });
      res.end("Errore nel caricamento di index.html");
      return;
    }

    res.writeHead(200, { "Content-Type": "text/html; charset=utf-8" });
    res.end(data);
  });
});

server.listen(PORT, HOST, () => {
  console.log(`Server avviato su http://${HOST}:${PORT}`);
});
