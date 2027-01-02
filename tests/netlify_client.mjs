// Sends the requests given on standard input to the Netlify function and prints its answers as JSON.
import { readFileSync } from "node:fs";
import handler, { config } from "../netlify/functions/api.mts";

const answers = [];
for (const { path, body, headers } of JSON.parse(readFileSync(0, "utf8"))) {
  const started = performance.now();
  const init = body === undefined ? { headers } : { method: "POST", body: JSON.stringify(body), headers };
  const response = await handler(new Request(`https://atlas.test${path}`, init));
  answers.push({ status: response.status, body: await response.json(), seconds: (performance.now() - started) / 1000 });
}
console.log(JSON.stringify({ config, answers }));
