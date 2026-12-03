import { Fragment } from 'react';

// Render the supported Markdown syntax as text and React elements. HTML is never interpreted.
const inlinePattern = /(`[^`\n]+`|\*\*[^*\n]+\*\*|__[^_\n]+__|\*[^*\n]+\*|_\S[^_\n]*_|\[[^\]\n]+\]\([^\s)]+\))/g;

function safeLink(href) {
  try {
    const url = new URL(href);
    return ['https:', 'http:', 'mailto:'].includes(url.protocol) ? url.href : null;
  } catch {
    return null;
  }
}

function inline(text) {
  return text.split(inlinePattern).map((part, index) => {
    if (index % 2 === 0) return part;
    if (part.startsWith('`')) return <code key={index}>{part.slice(1, -1)}</code>;
    if (part.startsWith('**') || part.startsWith('__')) {
      return <strong key={index}>{part.slice(2, -2)}</strong>;
    }
    if (part.startsWith('*') || part.startsWith('_')) return <em key={index}>{part.slice(1, -1)}</em>;
    const [, title, href] = part.match(/^\[([^\]]+)\]\((.*)\)$/);
    const url = safeLink(href);
    return url ? <a key={index} href={url} target="_blank" rel="noopener noreferrer">{title}</a> : title;
  });
}

const listItem = /^(\s*)([-+*]|\d+\.)\s+(.*)$/;

function renderList(lines, start, indent) {
  const items = [];
  const marker = lines[start].match(listItem)[2];
  const ordered = marker.endsWith('.');
  let index = start;
  while (index < lines.length) {
    const match = lines[index].match(listItem);
    if (!match || match[1].length < indent) break;
    if (match[1].length > indent) {
      const nested = renderList(lines, index, match[1].length);
      items[items.length - 1].push(nested.node);
      index = nested.index;
      continue;
    }
    if (match[2].endsWith('.') !== ordered) break;
    items.push(inline(match[3]));
    index += 1;
  }
  const List = ordered ? 'ol' : 'ul';
  return {
    node: <List key={start} start={ordered ? parseInt(marker, 10) : undefined}>
      {items.map((item, i) => <li key={i}>{item}</li>)}
    </List>,
    index,
  };
}

export default function MessageMarkdown({ text }) {
  const lines = text.replace(/\r\n?/g, '\n').split('\n');
  const blocks = [];
  let index = 0;
  while (index < lines.length) {
    const line = lines[index];
    const key = index++;
    if (!line.trim()) continue;
    if (line.trimStart().startsWith('```')) {
      const code = [];
      while (index < lines.length && !lines[index].trimStart().startsWith('```')) code.push(lines[index++]);
      if (index < lines.length) index += 1;
      blocks.push(<pre key={key}><code>{code.join('\n')}</code></pre>);
      continue;
    }
    const heading = line.match(/^#{1,6}\s+(.*)$/);
    if (heading) {
      blocks.push(<h3 key={key}>{inline(heading[1])}</h3>);
      continue;
    }
    const item = line.match(listItem);
    if (item) {
      const list = renderList(lines, key, item[1].length);
      blocks.push(list.node);
      index = list.index;
      continue;
    }
    if (line.startsWith('> ')) {
      blocks.push(<blockquote key={key}>{inline(line.slice(2))}</blockquote>);
      continue;
    }
    const paragraph = [line];
    while (index < lines.length && lines[index].trim() && !listItem.test(lines[index])
      && !/^(?:\s*```|#{1,6}\s|>\s)/.test(lines[index])) {
      paragraph.push(lines[index++]);
    }
    blocks.push(<p key={key}>{paragraph.map((part, i) =>
      <Fragment key={i}>{i > 0 && <br />}{inline(part)}</Fragment>
    )}</p>);
  }
  return <div className="markdown">{blocks}</div>;
}
