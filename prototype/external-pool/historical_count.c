#include <unistd.h>
#include <string.h>
#include <stdlib.h>
#include <stdio.h>
#include <fcntl.h>
#include <limits.h>
int main(int argc,char **argv){
 const char *name=0,*dir=0,*src="",*emit="",*outbin=getenv("SK_REAL");
 for(int i=1;i<argc;i++){
  if(!strcmp(argv[i],"--crate-name") && i+1<argc)name=argv[i+1];
  if(!strcmp(argv[i],"--out-dir") && i+1<argc)dir=argv[i+1];
  if(!strncmp(argv[i],"--emit=",7))emit=argv[i]+7;
  size_t n=strlen(argv[i]);if(n>3 && !strcmp(argv[i]+n-3,".rs"))src=argv[i];
 }
 if(name && dir && *emit && (strstr(emit,"link")||strstr(emit,"metadata"))){
   char b[8192]; int k=snprintf(b,sizeof b,"%s\t%s\t%s\t%s\n",dir,name,src,emit);
   int fd=open(getenv("SK_COUNT"),O_APPEND|O_CREAT|O_WRONLY,0600);if(fd>=0){if(k>0 && k<sizeof b)write(fd,b,k);close(fd);}
 }
 argv[0]=(char*)outbin;execv(outbin,argv);return 127;
}
