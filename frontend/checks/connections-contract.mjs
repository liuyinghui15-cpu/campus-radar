import assert from 'node:assert/strict';
import test from 'node:test';
import { validateConnections } from '../src/connections.ts';

const source={id:'synthetic-source',source_type:'email',label:'Synthetic',status:'connected',last_success_at:null,coverage_note:'Controlled test only'};
for(const mode of ['fixture','real']){
  test(`A valid ${mode} connection snapshot retains its own mode`,()=>{
    const snapshot=validateConnections({items:[source],data_mode:mode});
    assert.equal(snapshot.data_mode,mode);
    assert.equal(snapshot.items[0].status,'connected');
  });
}
for(const [name,mode] of [['missing',undefined],['null',null],['empty',''],['unknown','simulation'],['number',1],['array',['fixture']],['object',{mode:'fixture'}]]){
  test(`A connected source with ${name} mode cannot be trusted`,()=>{
    const value={items:[source]};
    if(mode!==undefined)value.data_mode=mode;
    assert.throws(()=>validateConnections(value),/来源状态/);
  });
}
for(const [name,items] of [['invalid items',null],['duplicate source IDs',[source,source]],['invalid timestamp',[{...source,last_success_at:'yesterday'}]],['invalid status type',[{...source,status:[]}]]]){
  test(`${name} still fails when the mode is valid`,()=>{
    assert.throws(()=>validateConnections({items,data_mode:'fixture'}),/来源状态/);
  });
}
test('A valid empty source list keeps its mode without inventing a connection',()=>{
  assert.deepEqual(validateConnections({items:[],data_mode:'fixture'}),{items:[],data_mode:'fixture'});
});
