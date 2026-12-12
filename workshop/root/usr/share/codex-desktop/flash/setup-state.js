// Saved account/project state does not prove the native desktop receiver is ready.
export function workshopReady(setup){return setup?.signedIn===true&&setup?.projectReady===true&&setup?.nativeReady===true;}
export function setupPending(setup){return setup?.signedIn!==false&&!workshopReady(setup);}
