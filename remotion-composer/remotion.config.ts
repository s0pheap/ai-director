// Remotion settings for every render started in this folder (npx remotion render / studio).
//
// Concurrency: how many headless Chrome tabs render frames at once. Remotion's default is half the
// CPU cores, with no regard to memory; each tab can take 1-2 GB, so on a laptop with 8-16 GB a
// render could use all the memory and freeze the PC. Here it is also held to one tab per 2.5 GB.
// A render's own --concurrency (video_compose's remotion_concurrency) still wins, and so does
// OM_REMOTION_CONCURRENCY when set.
import os from "node:os";
import { Config } from "@remotion/cli/config";

const GB = 1024 ** 3;
const fromEnv = Number(process.env.OM_REMOTION_CONCURRENCY);
const byCores = Math.floor(os.cpus().length / 2);
const byMemory = Math.floor(os.totalmem() / (2.5 * GB));
const concurrency = Number.isInteger(fromEnv) && fromEnv > 0 ? fromEnv : Math.max(1, Math.min(byCores, byMemory));

Config.setConcurrency(concurrency);
