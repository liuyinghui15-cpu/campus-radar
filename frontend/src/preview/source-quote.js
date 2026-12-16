export function sourceQuoteField(source,quote){
 if(!quote)return null;
 if(source.body.includes(quote))return 'body';
 if(source.subject.includes(quote))return 'subject';
 return null;
}

export function highlightQuote(text,quote,escape){
 if(!quote)return escape(text);
 return text.split(quote).map(escape).join(`<mark>${escape(quote)}</mark>`);
}
