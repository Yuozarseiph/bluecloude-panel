import {describe,it,expect} from 'vitest';
import {parseStatus} from './api';
describe('health contract',()=>{
 it('accepts API response',()=>expect(parseStatus({status:'ok'})).toEqual({status:'ready'}));
 it('accepts agent response',()=>expect(parseStatus({status:'ok',agent_version:'0.1.0'},true)).toEqual({status:'ready',version:'0.1.0'}));
 it('rejects invalid status and agent version',()=>{expect(parseStatus(null)).toEqual({status:'unavailable'});expect(parseStatus({status:'ok'},true)).toEqual({status:'unavailable'});expect(parseStatus({status:'ok',agent_version:'invalid'},true)).toEqual({status:'unavailable'});});
});
