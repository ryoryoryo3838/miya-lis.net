// SPDX-License-Identifier: CC0-1.0
// Each page answers in Japanese and in English at one address. The forest
// renders the English version of a tree as its own tree, id + "-en"
// (aboutme-en beside aboutme); this Worker serves it at the Japanese tree's
// address:
//
// - /aboutme/?lang=en answers with aboutme-en, /aboutme/?lang=ja with aboutme,
//   and either remembers the choice in a cookie, since Forester's own links
//   carry no ?lang;
// - /aboutme/ answers in the language the cookie names, Japanese without one;
// - /aboutme-en/ is redirected to /aboutme/?lang=en, so every link to a page
//   is the same in both languages.
//
// /admin is not a page: it sends to the owner's own site, which asks for a
// login. Nothing of that site is served here. No note can have the id "admin".
//
// A page without an English version answers in Japanese whatever is asked.
// Everything that is not a page goes straight to the static assets.

const EN = "-en";
const HOME = "index";
const ADMIN = "https://admin.miya-lis.net/";
const YEAR = 60 * 60 * 24 * 365;

function language(request, url) {
  const asked = url.searchParams.get("lang");
  if (asked === "en" || asked === "ja") return { lang: asked, asked: true };
  const cookie = /(?:^|;\s*)lang=(en|ja)(?:;|$)/.exec(request.headers.get("Cookie") || "");
  return { lang: cookie ? cookie[1] : "ja", asked: false };
}

// The tree a page path names: "/" is Home, "/aboutme/" and
// "/aboutme/index.html" are aboutme. Anything else is not a page.
function tree(pathname) {
  if (pathname === "/" || pathname === "/index.html") return HOME;
  const m = /^\/([^/]+)\/(?:index\.html)?$/.exec(pathname);
  return m ? decodeURIComponent(m[1]) : null;
}

function route(id) {
  return id === HOME ? "/" : "/" + encodeURIComponent(id) + "/";
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (url.pathname === "/admin" || url.pathname === "/admin/") return Response.redirect(ADMIN, 302);

    const id = tree(url.pathname);
    if (id === null) return env.ASSETS.fetch(request);

    if (id.endsWith(EN) && id.length > EN.length) {
      const to = new URL(route(id.slice(0, -EN.length)), url);
      to.search = url.search;
      to.searchParams.set("lang", "en");
      return Response.redirect(to.toString(), 301);
    }

    const { lang, asked } = language(request, url);
    let response = null;
    if (lang === "en") {
      const english = await env.ASSETS.fetch(new Request(new URL(route(id + EN), url), request));
      if (english.ok) response = english;
    }
    if (!response) response = await env.ASSETS.fetch(request);

    response = new Response(response.body, response);
    // One address, two documents: a cache must key on the cookie too.
    response.headers.append("Vary", "Cookie");
    response.headers.set("Cache-Control", "private, no-cache");
    if (asked) {
      response.headers.append("Set-Cookie", `lang=${lang}; Path=/; Max-Age=${YEAR}; SameSite=Lax; Secure`);
    }
    return response;
  },
};
