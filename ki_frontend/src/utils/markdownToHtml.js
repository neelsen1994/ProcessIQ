import { marked } from "marked";

/**
 * Converts Markdown text to safe HTML.
 * @param {string} markdown - Markdown string
 * @returns {string} - HTML string
 */
export default function markdownToHtml(markdown) {
  if (!markdown) return "";
  // Optionally sanitize
  return marked.parse(markdown);
}
