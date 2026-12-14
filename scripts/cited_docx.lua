-- Run after citeproc. Pandoc reads inline Word bookmarks back into the
-- document, but may discard bookmarks surrounding whole paragraphs.
if FORMAT ~= 'docx' then return {} end

function Div(bib)
  if not bib.classes:includes('csl-bib-body') then return end

  for _, entry in ipairs(bib.content) do
    if entry.t == 'Div' and entry.classes:includes('csl-entry')
        and entry.identifier:match('^ref%-.+') then
      local para = entry.content[1]
      if #entry.content == 1 and (para.t == 'Para' or para.t == 'Plain') then
        -- Keep the exact target of the existing links, once, in the entry.
        para.content = {pandoc.Span(para.content, pandoc.Attr(entry.identifier))}
        entry.content[1] = para
        entry.identifier = ''
      end
    end
  end
  return bib
end
