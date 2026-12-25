/* ============================================================
 * WHP Markdown — 轻量 Markdown 渲染 + 语法高亮（无外部依赖）
 * 暴露 window.WHPMarkdown = { render, escapeHtml, highlight }
 * ============================================================ */
(function (global) {
  'use strict';

  function escapeHtml(s) {
    return String(s)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  /* ------------------------------------------------------------
   * 语法高亮
   * ------------------------------------------------------------ */
  var KW = {
    js: 'const let var function return if else for while do switch case break continue new class extends super import export from default async await try catch finally throw typeof instanceof in of this null undefined true false yield delete void static get set as interface type enum implements readonly public private protected declare namespace module require',
    py: 'def class return if elif else for while in not and or import from as with try except finally raise lambda pass break continue global nonlocal assert del yield async await True False None self match case print',
    c: 'int long short char float double void bool boolean byte string auto const static struct class public private protected return if else for while do switch case break continue new delete this null nullptr true false import package interface extends implements enum func var let fn mut pub use impl trait match go defer chan map range type typedef namespace using template typename virtual override async await try catch throw final super record sealed val when object instanceof sizeof include define NULL undefined unsigned signed package synchronized volatile transient abstract assert goto extern register union',
    sql: 'select from where insert into values update set delete join left right inner outer full on group by order limit offset as and or not null is in like between create table alter drop index primary key foreign references distinct union all having case when then else end exists count sum avg min max view if replace truncate grant revoke begin commit rollback transaction procedure function trigger default unique check constraint add column modify',
    sh: 'if then else elif fi for in do done while until case esac function return export local readonly echo cd exit set unset source alias sudo apt npm pip python node docker git curl wget cat ls rm mkdir cp mv grep sed awk chmod true false test printf read shift trap wait eval exec which find'
  };

  var FAMILY_ALIAS = {
    javascript: 'js', js: 'js', jsx: 'js', ts: 'js', typescript: 'js', tsx: 'js', mjs: 'js', cjs: 'js', node: 'js',
    json: 'json', jsonc: 'json',
    python: 'py', py: 'py', python3: 'py',
    java: 'c', kotlin: 'c', kt: 'c', c: 'c', h: 'c', cpp: 'c', 'c++': 'c', cc: 'c', cxx: 'c', hpp: 'c',
    cs: 'c', csharp: 'c', go: 'c', golang: 'c', rust: 'c', rs: 'c', swift: 'c', scala: 'c', dart: 'c',
    sql: 'sql', mysql: 'sql', postgres: 'sql', postgresql: 'sql', sqlite: 'sql', plsql: 'sql',
    bash: 'sh', sh: 'sh', shell: 'sh', zsh: 'sh', console: 'sh', bat: 'sh', cmd: 'sh', powershell: 'sh', ps1: 'sh',
    html: 'html', xml: 'html', svg: 'html', vue: 'html',
    css: 'css', scss: 'css', less: 'css',
    yaml: 'yaml', yml: 'yaml',
    diff: 'diff', patch: 'diff'
  };

  var DQ = '"(?:\\\\.|[^"\\\\\\n])*"';
  var SQ = "'(?:\\\\.|[^'\\\\\\n])*'";
  var NUM = '(?:\\b0[xX][0-9a-fA-F]+\\b|\\b\\d+(?:\\.\\d+)?(?:[eE][+-]?\\d+)?\\b)';
  var FN = '\\b[A-Za-z_$][\\w$]*(?=\\s*\\()';

  function kwRe(words, anyCase) {
    var list = words.split(/\s+/).filter(Boolean);
    if (anyCase) {
      var set = {};
      list.forEach(function (w) { set[w.toLowerCase()] = 1; set[w.toUpperCase()] = 1; });
      list = Object.keys(set);
    }
    return '\\b(?:' + list.join('|') + ')\\b';
  }

  var RULES_CACHE = {};

  function buildRules(fam) {
    if (RULES_CACHE[fam]) return RULES_CACHE[fam];
    var parts = [];
    var add = function (pattern, cls) { parts.push({ pattern: pattern, cls: cls }); };

    if (fam === 'js') {
      add('//[^\\n]*|/\\*[\\s\\S]*?\\*/', 'tok-c');
      add('`(?:\\\\[\\s\\S]|[^`\\\\])*`|' + DQ + '|' + SQ, 'tok-s');
      add(NUM, 'tok-n');
      add(kwRe(KW.js), 'tok-k');
      add(FN, 'tok-f');
    } else if (fam === 'py') {
      add('#[^\\n]*', 'tok-c');
      add('"""[\\s\\S]*?"""|\'\'\'[\\s\\S]*?\'\'\'|' + DQ + '|' + SQ, 'tok-s');
      add(NUM, 'tok-n');
      add(kwRe(KW.py), 'tok-k');
      add(FN, 'tok-f');
    } else if (fam === 'c') {
      add('//[^\\n]*|/\\*[\\s\\S]*?\\*/', 'tok-c');
      add(DQ + '|' + SQ, 'tok-s');
      add(NUM, 'tok-n');
      add(kwRe(KW.c), 'tok-k');
      add(FN, 'tok-f');
    } else if (fam === 'sql') {
      add('--[^\\n]*|/\\*[\\s\\S]*?\\*/', 'tok-c');
      add("'(?:''|[^'])*'|" + DQ, 'tok-s');
      add(NUM, 'tok-n');
      add(kwRe(KW.sql, true), 'tok-k');
      add(FN, 'tok-f');
    } else if (fam === 'sh') {
      add('#[^\\n]*', 'tok-c');
      add(DQ + '|' + SQ, 'tok-s');
      add('\\$\\{[^}]*\\}|\\$[A-Za-z_][A-Za-z0-9_]*', 'tok-t');
      add(NUM, 'tok-n');
      add(kwRe(KW.sh), 'tok-k');
      add(FN, 'tok-f');
    } else if (fam === 'json') {
      add('"(?:\\\\.|[^"\\\\\\n])*"(?=\\s*:)', 'tok-f');
      add(DQ, 'tok-s');
      add(NUM, 'tok-n');
      add(kwRe('true false null'), 'tok-k');
    } else if (fam === 'html') {
      add('<!--[\\s\\S]*?-->', 'tok-c');
      add(DQ + '|' + SQ, 'tok-s');
      add('<\\/?[A-Za-z][\\w:-]*|\\/?>', 'tok-k');
      add('(?<=[\\s<])[A-Za-z_:@][\\w:.-]*(?==)', 'tok-f');
      add(NUM, 'tok-n');
    } else if (fam === 'css') {
      add('/\\*[\\s\\S]*?\\*/', 'tok-c');
      add(DQ + '|' + SQ, 'tok-s');
      add('#[0-9a-fA-F]{3,8}\\b', 'tok-n');
      add('\\b\\d+(?:\\.\\d+)?(?:px|em|rem|%|vh|vw|s|ms|deg|fr|pt)?\\b', 'tok-n');
      add('@[\\w-]+|!important', 'tok-k');
      add('[-A-Za-z]+(?=\\s*:)', 'tok-f');
    } else if (fam === 'yaml') {
      add('#[^\\n]*', 'tok-c');
      add(DQ + '|' + SQ, 'tok-s');
      add(NUM, 'tok-n');
      add(kwRe('true false null yes no on off'), 'tok-k');
      add('^[ \\t]*[A-Za-z_][\\w.-]*(?=\\s*:)', 'tok-f');
      add('^[ \\t]*-(?=[ \\t])', 'tok-p');
    } else if (fam === 'diff') {
      add('^@@[^\\n]*', 'tok-p');
      add('^\\+[^\\n]*', 'tok-s');
      add('^-[^\\n]*', 'tok-k');
      add('^![^\\n]*', 'tok-n');
    }

    if (!parts.length) {
      RULES_CACHE[fam] = null;
      return null;
    }
    var source = parts.map(function (p) { return '(' + p.pattern + ')'; }).join('|');
    var rules = {
      re: new RegExp(source, 'gm'),
      classes: parts.map(function (p) { return p.cls; })
    };
    // yaml 的 key / bullet 规则带 ^，而 re 是多行模式；其他规则不受影响
    RULES_CACHE[fam] = rules;
    return rules;
  }

  function highlight(code, lang) {
    var fam = FAMILY_ALIAS[String(lang || '').toLowerCase().trim()];
    if (!fam) return escapeHtml(code);
    var rules = buildRules(fam);
    if (!rules) return escapeHtml(code);

    var re = rules.re;
    var out = '';
    var last = 0;
    var m;
    re.lastIndex = 0;
    while ((m = re.exec(code)) !== null) {
      if (m[0] === '') { re.lastIndex++; continue; }
      if (m.index > last) out += escapeHtml(code.slice(last, m.index));
      var cls = '';
      for (var i = 1; i < m.length; i++) {
        if (m[i] !== undefined) { cls = rules.classes[i - 1]; break; }
      }
      out += '<span class="' + cls + '">' + escapeHtml(m[0]) + '</span>';
      last = m.index + m[0].length;
    }
    if (last < code.length) out += escapeHtml(code.slice(last));
    return out;
  }

  /* ------------------------------------------------------------
   * Markdown 块级解析
   * ------------------------------------------------------------ */
  function isListLine(line) {
    return /^\s*(?:[-*+]|\d{1,9}[.)])\s+/.test(line);
  }

  function isFenceLine(line) {
    return /^ {0,3}(?:`{3,}|~{3,})/.test(line);
  }

  function isBlockStart(line) {
    return /^ {0,3}#{1,6}[ \t]+/.test(line) ||
      /^ {0,3}>/.test(line) ||
      isListLine(line) ||
      isFenceLine(line) ||
      /^ {0,3}(?:(?:-\s*){3,}|(?:\*\s*){3,}|(?:_\s*){3,})$/.test(line);
  }

  function isTableSeparator(line) {
    return line.indexOf('|') !== -1 &&
      /^\s*\|?\s*:?-+:?\s*(?:\|\s*:?-+:?\s*)*\|?\s*$/.test(line);
  }

  function splitRow(line) {
    var s = line.trim();
    if (s.charAt(0) === '|') s = s.slice(1);
    if (s.charAt(s.length - 1) === '|') s = s.slice(0, -1);
    return s.split(/(?<!\\)\|/).map(function (c) {
      return c.trim().replace(/\\\|/g, '|');
    });
  }

  function sanitizeUrl(url) {
    var u = String(url || '').trim();
    if (/^(https?:\/\/|mailto:|#|\/)/i.test(u)) return u;
    return '#';
  }

  function inline(text) {
    var codes = [];
    var s = escapeHtml(text);

    // 行内代码（最先占位，避免内部被后续规则改写）
    s = s.replace(/(`+)([\s\S]+?)\1(?!`)/g, function (_, ticks, code) {
      codes.push(code.replace(/^ | $/g, ''));
      return '\u0000C' + (codes.length - 1) + '\u0000';
    });

    // 图片与链接
    s = s.replace(/!\[([^\]]*)\]\(([^()\s]+)\)/g, function (_, alt, url) {
      return '<img src="' + sanitizeUrl(url) + '" alt="' + alt + '" loading="lazy">';
    });
    s = s.replace(/\[([^\]]+)\]\(([^()\s]+)\)/g, function (_, label, url) {
      return '<a href="' + sanitizeUrl(url) + '" target="_blank" rel="noopener noreferrer">' + label + '</a>';
    });
    // 裸链接
    s = s.replace(/(^|[\s(（])(https?:\/\/[^\s<>()（）]+)/g, function (_, pre, url) {
      var clean = url.replace(/[.,;:!?。，；：！？]+$/, '');
      var tail = url.slice(clean.length);
      return pre + '<a href="' + clean + '" target="_blank" rel="noopener noreferrer">' + clean + '</a>' + tail;
    });

    // 强调
    s = s.replace(/\*\*(?!\s)([\s\S]+?)(?<!\s)\*\*/g, '<strong>$1</strong>');
    s = s.replace(/__(?!\s)([\s\S]+?)(?<!\s)__/g, '<strong>$1</strong>');
    s = s.replace(/(^|[^\w*])\*(?!\s)([^*\n]+?)(?<!\s)\*(?!\*)/g, '$1<em>$2</em>');
    s = s.replace(/(^|[^\w])_(?!\s)([^_\n]+?)(?<!\s)_(?!\w)/g, '$1<em>$2</em>');
    s = s.replace(/~~(?!\s)([\s\S]+?)(?<!\s)~~/g, '<del>$1</del>');

    // 还原行内代码
    s = s.replace(/\u0000C(\d+)\u0000/g, function (_, i) {
      return '<code class="inline-code">' + codes[Number(i)] + '</code>';
    });

    return s.replace(/\n/g, '<br>');
  }

  function parseList(lines) {
    var items = [];
    for (var i = 0; i < lines.length; i++) {
      var raw = lines[i];
      if (!raw.trim()) continue;
      var m = raw.match(/^(\s*)([-*+]|\d{1,9}[.)])\s+(.*)$/);
      if (m) {
        items.push({
          indent: m[1].replace(/\t/g, '    ').length,
          ordered: /\d/.test(m[2]),
          text: m[3]
        });
      } else if (items.length) {
        items[items.length - 1].text += '\n' + raw.trim();
      }
    }
    if (!items.length) return '';

    var html = '';
    var stack = [];
    for (var k = 0; k < items.length; k++) {
      var it = items[k];
      var tag = it.ordered ? 'ol' : 'ul';
      while (stack.length && it.indent < stack[stack.length - 1].indent) {
        html += '</li></' + stack.pop().tag + '>';
      }
      if (!stack.length || it.indent > stack[stack.length - 1].indent) {
        html += '<' + tag + '>';
        stack.push({ indent: it.indent, tag: tag });
      } else if (stack[stack.length - 1].tag !== tag) {
        html += '</li></' + stack.pop().tag + '><' + tag + '>';
        stack.push({ indent: it.indent, tag: tag });
      } else {
        html += '</li>';
      }
      var text = it.text;
      var task = '';
      var tm = text.match(/^\[([ xX])\]\s+([\s\S]*)$/);
      if (tm) {
        task = '<input type="checkbox" disabled' + (tm[1].trim() ? ' checked' : '') + '>';
        text = tm[2];
      }
      html += '<li>' + task + inline(text);
    }
    while (stack.length) html += '</li></' + stack.pop().tag + '>';
    return html;
  }

  function renderBlocks(text) {
    var lines = text.split('\n');
    var out = '';
    var i = 0;
    while (i < lines.length) {
      var line = lines[i];
      if (!line.trim()) { i++; continue; }

      // 标题
      var hm = line.match(/^ {0,3}(#{1,6})[ \t]+(.*?)[ \t]*#*[ \t]*$/);
      if (hm) {
        var lv = hm[1].length;
        out += '<h' + lv + '>' + inline(hm[2]) + '</h' + lv + '>';
        i++;
        continue;
      }

      // 分隔线
      if (/^ {0,3}(?:(?:-\s*){3,}|(?:\*\s*){3,}|(?:_\s*){3,})$/.test(line)) {
        out += '<hr>';
        i++;
        continue;
      }

      // 引用块
      if (/^ {0,3}>/.test(line)) {
        var qbuf = [];
        while (i < lines.length && lines[i].trim()) {
          if (/^ {0,3}>/.test(lines[i])) {
            qbuf.push(lines[i].replace(/^ {0,3}> ?/, ''));
            i++;
          } else if (qbuf.length && !isBlockStart(lines[i])) {
            qbuf.push(lines[i]);
            i++;
          } else {
            break;
          }
        }
        out += '<blockquote>' + renderBlocks(qbuf.join('\n')) + '</blockquote>';
        continue;
      }

      // 表格
      if (line.indexOf('|') !== -1 && i + 1 < lines.length && isTableSeparator(lines[i + 1])) {
        var header = splitRow(line);
        var aligns = splitRow(lines[i + 1]).map(function (c) {
          var l = /^\s*:/.test(c);
          var r = /:\s*$/.test(c);
          return l && r ? 'center' : r ? 'right' : l ? 'left' : '';
        });
        i += 2;
        var rows = [];
        while (i < lines.length && lines[i].trim() && lines[i].indexOf('|') !== -1) {
          rows.push(splitRow(lines[i]));
          i++;
        }
        var t = '<div class="table-wrap"><table><thead><tr>';
        t += header.map(function (h, k) {
          return '<th' + (aligns[k] ? ' style="text-align:' + aligns[k] + '"' : '') + '>' + inline(h) + '</th>';
        }).join('');
        t += '</tr></thead><tbody>';
        rows.forEach(function (cells) {
          t += '<tr>';
          for (var c = 0; c < header.length; c++) {
            t += '<td' + (aligns[c] ? ' style="text-align:' + aligns[c] + '"' : '') + '>' + inline(cells[c] || '') + '</td>';
          }
          t += '</tr>';
        });
        t += '</tbody></table></div>';
        out += t;
        continue;
      }

      // 列表
      if (isListLine(line)) {
        var lbuf = [];
        while (i < lines.length) {
          if (isListLine(lines[i]) || (/^\s{2,}\S/.test(lines[i]) && lbuf.length)) {
            lbuf.push(lines[i]);
            i++;
            continue;
          }
          if (!lines[i].trim()) {
            var j = i + 1;
            while (j < lines.length && !lines[j].trim()) j++;
            if (j < lines.length && isListLine(lines[j])) { i++; continue; }
          }
          break;
        }
        out += parseList(lbuf);
        continue;
      }

      // 段落
      var pbuf = [];
      while (i < lines.length && lines[i].trim() && !isBlockStart(lines[i])) {
        pbuf.push(lines[i]);
        i++;
      }
      if (!pbuf.length) { pbuf.push(lines[i]); i++; }
      out += '<p>' + inline(pbuf.join('\n')) + '</p>';
    }
    return out;
  }

  /* ------------------------------------------------------------
   * 代码块 + 顶层渲染
   * ------------------------------------------------------------ */
  var COPY_SVG = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="9" y="9" width="11" height="11" rx="2"/><path d="M5 15V6a2 2 0 0 1 2-2h9"/></svg>';

  function renderCodeBlock(lang, code) {
    var clean = String(lang || '').toLowerCase().replace(/[^\w+#.-]/g, '').slice(0, 24);
    var label = clean || 'text';
    return '<div class="code-block">' +
      '<div class="code-head"><span class="code-lang">' + escapeHtml(label) + '</span>' +
      '<button class="code-copy" type="button" data-copy>' + COPY_SVG + '<span>复制</span></button></div>' +
      '<pre><code>' + highlight(code, clean) + '</code></pre>' +
      '</div>';
  }

  function renderMarkdown(src) {
    if (src == null) return '';
    var text = String(src).replace(/\r\n?/g, '\n');
    var lines = text.split('\n');
    var segs = [];
    var buf = [];
    var i = 0;

    while (i < lines.length) {
      var line = lines[i];
      var open = line.match(/^ {0,3}(`{3,}|~{3,})[ \t]*([^\s`]*)/);
      if (open && !(open[1][0] === '`' && line.indexOf('`', line.indexOf(open[1]) + open[1].length) !== -1)) {
        if (buf.length) { segs.push({ kind: 'md', text: buf.join('\n') }); buf = []; }
        var fch = open[1][0];
        var flen = open[1].length;
        var lang = open[2] || '';
        var codeLines = [];
        i++;
        while (i < lines.length) {
          var close = lines[i].match(/^ {0,3}(`{3,}|~{3,})[ \t]*$/);
          if (close && close[1][0] === fch && close[1].length >= flen) { i++; break; }
          codeLines.push(lines[i]);
          i++;
        }
        segs.push({ kind: 'code', lang: lang, code: codeLines.join('\n') });
        continue;
      }
      buf.push(line);
      i++;
    }
    if (buf.length) segs.push({ kind: 'md', text: buf.join('\n') });

    var html = '';
    for (var s = 0; s < segs.length; s++) {
      if (segs[s].kind === 'code') {
        html += renderCodeBlock(segs[s].lang, segs[s].code);
      } else {
        html += renderBlocks(segs[s].text);
      }
    }
    return html;
  }

  global.WHPMarkdown = {
    render: renderMarkdown,
    escapeHtml: escapeHtml,
    highlight: highlight
  };
})(typeof window !== 'undefined' ? window : globalThis);
