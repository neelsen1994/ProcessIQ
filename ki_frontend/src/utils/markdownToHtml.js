import { marked } from "marked";
import DOMPurify from "dompurify";

marked.setOptions({ gfm: true, breaks: true });

export default function markdownToHtml(markdown) {
  if (!markdown) return "";
  const rawHtml = marked.parse(markdown);
  return DOMPurify.sanitize(rawHtml, { USE_PROFILES: { html: true } });
}
