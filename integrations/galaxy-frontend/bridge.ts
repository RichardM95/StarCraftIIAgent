import {Parser, TypeChecker, IntrinsicType, LiteralType, TypeFlags, bindSourceFile, getLineAndCharacterOfPosition, SyntaxKind} from './upstream/index.js';
import fs from 'node:fs';
import {forEachChild,getSourceFileOfNode} from './upstream/utils.js';
// The pinned checker only accepts numeric literals on one side of a comparison.
// Preserve its assignment rules and all nonnumeric comparisons unchanged.
const originalComparable = IntrinsicType.prototype.isComparableTo;
IntrinsicType.prototype.isComparableTo = function(target) {
  const numeric = TypeFlags.Byte | TypeFlags.Integer | TypeFlags.Fixed;
  if ((this.flags & numeric) && target instanceof LiteralType && target.value.kind === SyntaxKind.NumericLiteral) return true;
  return originalComparable.call(this, target);
};
const input=JSON.parse(fs.readFileSync(0,'utf8'));
const documents=new Map(); const qualifiedDocuments=new Map();
const fileByName=new Map<string,string>();
const globals=new Map<string,any>();
const host={documents,qualifiedDocuments,resolveGlobalSymbol:(name:string)=>globals.get(name)};
const parser=new Parser();
for(const [name,text] of Object.entries(input.files)) {
  if(!fileByName.has(name.toLowerCase()))fileByName.set(name.toLowerCase(),name);
  const sf=parser.parseFile(name,text as string); documents.set(name,sf);
  qualifiedDocuments.set(name.toLowerCase().replace(/\.galaxy$/,''),new Map([[name,sf]]));
}
const diagnostics:any[]=[];
function add(d:any){
  const pos=d.file && d.start!==undefined ? getLineAndCharacterOfPosition(d.file,d.start):{line:0,character:0};
  diagnostics.push({file:d.file?.fileName,line:pos.line+1,column:pos.character+1,
    severity:d.category===1?'error':d.category===2?'warning':'hint',code:d.code,message:d.messageText});
}
// Reject include cycles explicitly; upstream recursion suppresses repeated files.
const visiting=new Set();const visited=new Set();
function cycle(name:string){
 if(visiting.has(name))throw Error('include cycle: '+name);
 if(visited.has(name))return;
 visiting.add(name);
 for(const statement of documents.get(name).statements){
  if(statement.kind!==SyntaxKind.IncludeStatement)continue;
  const key=(statement.path.value.replace(/\\/g,'/').replace(/\.galaxy$/i,'')+'.galaxy').toLowerCase();
  const target=fileByName.get(key);
  if(target)cycle(target);
 }
 visiting.delete(name);visited.add(name);
}
try{cycle(input.entry);}catch(e){diagnostics.push({severity:'error',code:'include_cycle',message:String(e),file:input.entry,line:1,column:1});}
// Only bind the entry's include closure. Unrelated MapScript files must not
// introduce symbols, duplicate declarations or parser errors into this build.
for(const name of [...documents.keys()])if(!visited.has(name)&&!visiting.has(name))documents.delete(name);
for(const sf of documents.values()) {
  sf.parseDiagnostics.forEach(add);
  bindSourceFile(sf,host);
  // The binder checks its own container first. Preserve the first provider
  // among previously bound documents, including forward declarations.
  for(const [name,symbol] of sf.symbol.members)if(!globals.has(name))globals.set(name,symbol);
}
const entry=documents.get(input.entry);
if(!entry)throw Error('entry missing');
const checker=new TypeChecker(host);
const checked=checker.checkSourceFileRecursively(entry);
for(const ds of checked.diagnostics.values())ds.forEach(add);
const result:any={diagnostics,files:[...checked.sourceFiles.keys()],complete:true};
if(input.symbols){
  const rows:any[]=[];
  // The upstream diagnostic helper scans from line 0 for each position.
  // Binding output resolves hundreds of thousands of positions per project.
  const location=(node:any)=>{
    const file=getSourceFileOfNode(node);
    const starts=file.lineMap;
    let lo=0, hi=starts.length;
    while(lo<hi){
      const mid=(lo+hi)>>>1;
      if(starts[mid]<=node.pos)lo=mid+1;
      else hi=mid;
    }
    return {file:file.fileName,line:lo||1,column:lo ? node.pos-starts[lo-1]+1 : 1};
  };
  const definitions=new WeakMap();
  const definition=(decl:any)=>{
    if(!decl)return undefined;
    let cached=definitions.get(decl);
    if(!cached){
      const position=location(decl);
      cached={position,key:position.file+'#'+decl.pos};
      definitions.set(decl,cached);
    }
    return cached;
  };
  for(const sf of documents.values()){
    const visit=(node:any,fn?:any)=>{
      if(node.kind===SyntaxKind.FunctionDeclaration)fn=node;
      if(node.kind===SyntaxKind.IncludeStatement){
        const p=location(node);
        if(input.symbolRows===1)
          rows.push([node.path.value,'include',null,null,p.file,p.line,p.column,null,null,null,null,null]);
        else rows.push({...p,name:node.path.value,role:'include'});
      }
      if(node.kind===SyntaxKind.Identifier){
        const parent=node.parent;
        const decl=parent.name===node && !!parent.symbol;
        const call=parent.kind===SyntaxKind.CallExpression && parent.expression===node;
        let symbol;
        try {symbol=decl ? parent.symbol : checker.getSymbolAtLocation(node);}
        catch {symbol=undefined;}
        const target=symbol?.valueDeclaration ?? symbol?.declarations?.[0];
        let role=decl?'definition':call?'call':'read';
        if(parent.kind===SyntaxKind.BinaryExpression && parent.left===node){
          const op=sf.text.slice(parent.operatorToken.pos,parent.operatorToken.end).trim();
          if(op==='=')role='write';
          else if(['+=','-=','*=','/=','%=','&=','|=','^=','<<=','>>='].includes(op))role='read_write';
        }
        const p=location(node), caller=fn?.name?.name, owner=definition(fn)?.key;
        const dest=definition(target), d=dest?.position;
        if(input.symbolRows===1){
          // Matches graph_symbols.py. Keep source maps and GUI builds on the object protocol.
          rows.push([node.name,role,owner,dest?.key,p.file,p.line,p.column,caller,
            d?.file,d?.line,d?.column,target?.kind]);
        }else{
          rows.push({...p,name:node.name,role,caller,owner,target:dest?.key,
            definition:d,kind:target?.kind,bound:!!target});
        }
      }
      forEachChild(node,child=>{visit(child,fn);});
    };
    visit(sf);
  }
  if(input.symbolRows===1)result.symbolRowsV1=rows;
  else result.symbols=rows;
}
process.stdout.write(JSON.stringify(result));
