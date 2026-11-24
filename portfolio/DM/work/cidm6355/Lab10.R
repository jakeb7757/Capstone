#Define and choose the dataset
Lab10Data<-read.csv(file.choose(),header=T)
#check the structure and dimensions of your data
str(Lab10Data)
dim(Lab10Data)
#Only include those attributes with Yes or No; remove the first attribute and check the dimension
Groups<-Lab10Data[2:303]
dim(Groups)
#install and use the library arules for association rule mining
install.packages("arules")
library(arules)
#to modify the dataset by removing false because we are interested in the rule that when one appears in a transaction another also appears
#Attention: there is a space in the front of "false"
Groups[Groups==" false"]<-NA
#Find rules with support at least 0.01, maximum of 3 items, minimum of 2 items, confidence at least 0.5; you will find that we have many rules
rules<-apriori(Groups,parameter=list(supp=0.01,minlen=2,maxlen=3,conf=0.5))
#install and use the library arulesviz to visualize the rules
install.packages("arulesViz")
library(arulesViz)
#visualize the rules by a default setting
plot(rules)
#visualize the rules iwth confidence as shading
plot(rules, measure=c("support", "lift"), shading="confidence")
#because we have too many rules, we need to trim down the rules to ones that are more important by setting a higher support
rules2<-apriori(Groups,parameter=list(supp=0.037,minlen=2,maxlen=3,conf=0.5))
#generate a summary of all the trimmed rules
summary(rules2)
#Look at and sort the rules using the inspect function
arules::inspect(sort(rules2, by="confidence"))
#convert rules2 as a dataframe
as(rules2, "data.frame")
#write the rules in a csv file
write(rules2, file="rules2.csv",sep=",",quote=TRUE,row.names=FALSE)
