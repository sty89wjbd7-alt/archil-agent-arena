#!/usr/bin/env node
// Static checker for arena submissions. Usage: node check.js <path-to-index.html>
// Checks 1-9: original arena basics. Checks 10-17: unified brief neon-survivor-1 (same brief as the PC arena Q1).
// Prints a JSON verdict to stdout. Zero dependencies.
const fs = require("fs");

const path = process.argv[2];
const out = { path, exists: false, bytes: 0, checks: {}, passed: 0, total: 0 };
function check(name, ok) { out.checks[name] = !!ok; out.total += 1; if (ok) out.passed += 1; }

let html = "";
try {
  const st = fs.statSync(path);
  out.exists = true;
  out.bytes = st.size;
  html = fs.readFileSync(path, "utf8");
} catch (e) {
  check("file_exists", false);
  console.log(JSON.stringify(out));
  process.exit(0);
}

check("file_exists", true);
check("min_size_3000_bytes", out.bytes >= 3000);
check("has_canvas", /<canvas[\s>]/i.test(html));
check("has_game_loop", /requestAnimationFrame|setInterval/.test(html));
// External resource references: attributes pointing at http(s), CSS url() imports, module imports.
const extPatterns = [
  /(src|href)\s*=\s*["']https?:\/\//i,
  /url\(\s*['"]?https?:\/\//i,
  /@import\s+["']https?:\/\//i,
  /<script[^>]+src\s*=/i,
  /<link[^>]+href\s*=/i,
];
check("no_external_resources", !extPatterns.some((re) => re.test(html)));
check("has_score", /score/i.test(html));
check("has_game_over", /game\s*over|游戏结束/i.test(html));
check("has_input_handling", /keydown|keyup|addEventListener\(\s*['"](key|mouse|touch|pointer|click)/i.test(html));
check("has_restart", /restart|重新开始|再来一局/i.test(html));

// --- Unified brief (neon-survivor-1) additional requirements ---
check("has_dash_mechanic", /(dash|冲刺|闪避)/i.test(html));
check("has_xp_progression", /(experience|xp\b|经验|level\s*up|升级)/i.test(html));
check("has_upgrade_choices", /(upgrade|强化|三选一)/i.test(html));
check("has_enemy_variety", /(elite|精英|重甲|armored|tank)/i.test(html));
check("has_webaudio_sfx", /AudioContext/.test(html));
check("has_mute_toggle", /(mute|静音)/i.test(html));
check("has_prevent_default", /preventDefault/.test(html));
check("has_resize_handling", /(addEventListener\(\s*['"]resize|onresize|devicePixelRatio)/.test(html));

console.log(JSON.stringify(out));
