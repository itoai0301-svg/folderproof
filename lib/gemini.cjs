'use strict';

// The same syntax constraints apply to every Gemini request. The board still
// has to validate quotes, coverage and evidence references against the index.
const string = {type:'string'};
const integer = {type:'integer'};
const array = items => ({type:'array',items});
const object = properties => ({type:'object', properties, required:Object.keys(properties)});
const strings = array(string);
const reading = object({readings:array(object({
  id:integer,
  facts:array(object({
    kind:{...string,enum:['fact','rule','exception','conflict','visual']},
    claim:string,quote:string,follow:strings
  }))
}))});
const answer = object({claims:array(object({text:string,ids:array(integer)})),
  unknowns:strings,conflicts:strings});
const audit = object({pass:{type:'boolean'},issues:strings});

function request(model, system, data, image, key) {
  const input = [{type:'text',text:JSON.stringify(data)}];
  if (image) input.push({type:'image',mime_type:'image/png',data:image});
  return {
    url:'https://generativelanguage.googleapis.com/v1beta/interactions',
    headers:{'x-goog-api-key':key,'Api-Revision':'2026-05-20'},
    body:JSON.stringify({
      model, store:false, system_instruction:system,input,
      response_format:{type:'text',mime_type:'application/json',
        schema:data.records ? reading : data.answer ? audit : answer}
    })
  };
}

function output(response) {
  if (!Array.isArray(response.steps)) throw Error('No Gemini steps');
  const last = response.steps.findLast(s=>s.type==='model_output');
  if (!Array.isArray(last?.content)) throw Error('No Gemini model output');
  return last.content.filter(c=>c.type==='text').map(c=>c.text).join('');
}
module.exports = {request,output};
