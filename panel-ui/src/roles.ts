import t from './locales/en.json';
export type Permissions={metrics:boolean;domains:boolean;audit:boolean};
export type CustomRole={name:string}&Permissions;
export type RoleOption={value:string;label:string};
export const emptyPermissions:Permissions={metrics:false,domains:false,audit:false};
export const roleOptions=(roles:CustomRole[]):RoleOption[]=>[
 {value:'user',label:t.management_user}, {value:'admin',label:t.management_administrator},
 ...roles.map(r=>({value:'custom:'+r.name,label:r.name}))
];
export const roleLabel=(role:string)=>role==='admin'?t.management_administrator:role==='user'?t.management_user:role.replace(/^custom:/,'');
